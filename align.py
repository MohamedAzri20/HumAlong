"""Match what Whisper heard against lyric lines.

- best_offset(): lyrics are known but their timing is off (YouTube intros etc.): find how far.
- SequentialAligner: lyrics are known but have no timing (pasted): give each line the moment
  it was heard, in order, filling gaps by interpolation.
"""
import re
import unicodedata
from difflib import SequenceMatcher

from lrc import Line


def norm(text):
    """Lowercase, no punctuation, single spaces. Works for any script."""
    t = unicodedata.normalize("NFKC", text or "").lower()
    t = "".join(ch if not unicodedata.category(ch).startswith(("P", "S")) else " " for ch in t)
    return re.sub(r"\s+", " ", t).strip()


def sim(a, b):
    a, b = norm(a), norm(b)
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def partial_sim(heard, line):
    """How well `heard` matches `line`, allowing `heard` to be only part of it (or vice versa)."""
    h, l = norm(heard), norm(line)
    if not h or not l:
        return 0.0
    short, long_ = (h, l) if len(h) <= len(l) else (l, h)
    if len(short) < 4:
        return 0.0
    best = SequenceMatcher(None, short, long_, autojunk=False).ratio()
    # slide the short text over the long one, word by word
    words = long_.split()
    n = len(short.split())
    for i in range(0, max(1, len(words) - n + 1)):
        chunk = " ".join(words[i:i + n])
        best = max(best, SequenceMatcher(None, short, chunk, autojunk=False).ratio())
    return best


def _starts_alike(heard, line):
    hw, lw = norm(heard).split(), norm(line).split()
    if not hw or not lw:
        return False
    k = min(2, len(hw), len(lw))
    return SequenceMatcher(None, " ".join(hw[:k]), " ".join(lw[:k]), autojunk=False).ratio() >= 0.75


def best_offset(heard, lines, min_score=0.62):
    """heard: [(text, song_pos)] in order. lines: [Line].
    Returns (offset, votes) where offset = song_pos - line.t, or None if not sure.
    Only heard lines that start like a lyric line are used, so their start times line up.
    Repeated lines (choruses) give several candidates; the offset most heard lines agree on wins."""
    texts = [l.text for l in lines]
    candidates = []
    for k, (h, pos) in enumerate(heard):
        if len(norm(h)) < 6:
            continue
        for i, t in enumerate(texts):
            if not t or not _starts_alike(h, t):
                continue
            s = partial_sim(h, t)
            if s < min_score:
                continue
            # the next heard line should also look like a following lyric line
            bonus = 0.0
            if k + 1 < len(heard) and i + 1 < len(texts):
                bonus = max(partial_sim(heard[k + 1][0], texts[j])
                            for j in range(i + 1, min(len(texts), i + 3)))
            candidates.append((pos - lines[i].t, s + 0.5 * bonus))
    if not candidates:
        return None
    best, best_weight, best_votes = None, 0.0, 0
    for off, _w in candidates:
        group = [(o, w) for o, w in candidates if abs(o - off) <= 0.8]
        weight = sum(w for _, w in group)
        if weight > best_weight:
            best_weight = weight
            best_votes = len(group)
            best = sum(o * w for o, w in group) / weight
    strong = best_votes >= 2 or best_weight >= 1.25
    return (round(best, 2), best_votes) if strong else None


def clean_pasted(text):
    """Pasted lyrics -> list of singable lines (drops [Chorus], (x2), empty lines)."""
    out = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        line = re.sub(r"^\[\d{1,3}:\d{1,2}(?:[.:]\d{1,3})?\]", "", line).strip()   # stray LRC tags
        if not line:
            continue
        if re.fullmatch(r"[\[\(].*[\]\)]", line):          # [Chorus], (Verse 2: X), (x2)
            continue
        line = re.sub(r"\s*[\(\[]\s*x\s*\d+\s*[\)\]]\s*$", "", line, flags=re.I)
        out.append(line)
    return out


class SequentialAligner:
    """Give pasted lines times as Whisper hears them, keeping them in order."""
    LOOKAHEAD = 6

    def __init__(self, texts):
        self.texts = list(texts)
        self.times = [None] * len(self.texts)
        self.ptr = 0                     # next line we expect to hear

    def feed(self, heard, t):
        """Heard text that started at lyric-time t. Returns the matched line index or None."""
        if not self.texts:
            return None
        lo = max(0, self.ptr - 1)
        hi = min(len(self.texts), self.ptr + self.LOOKAHEAD)
        best_j, best_s = None, 0.0
        for j in range(lo, hi):
            s = partial_sim(heard, self.texts[j])
            s -= 0.03 * max(0, j - self.ptr)          # prefer the nearest plausible line
            if s > best_s:
                best_j, best_s = j, s
        if best_j is None or best_s < 0.5:
            return None
        if self.times[best_j] is None:
            prev = max((x for x in self.times[:best_j] if x is not None), default=None)
            if prev is None or t > prev:
                self.times[best_j] = t
        self.ptr = max(self.ptr, best_j + 1)
        return best_j

    def matched(self):
        known = sum(1 for x in self.times if x is not None)
        return known / max(1, len(self.texts))

    def lines(self, final=False):
        """Timed lines. Gaps between matched lines are interpolated. Not final: lines after the last
        match get far-future times (shown as "next"). Final: they're spread out after the last match."""
        n = len(self.texts)
        times = list(self.times)
        known = [i for i, x in enumerate(times) if x is not None]
        if not known:
            if not final:
                return [Line(1e9 + i, t) for i, t in enumerate(self.texts)]
            return [Line(2.0 + 3.0 * i, t) for i, t in enumerate(self.texts)]
        first, last = known[0], known[-1]
        for i in range(first):                         # before the first match
            times[i] = max(0.0, times[first] - 3.0 * (first - i))
        for a, b in zip(known, known[1:]):            # between matches
            for i in range(a + 1, b):
                times[i] = times[a] + (times[b] - times[a]) * (i - a) / (b - a)
        for i in range(last + 1, n):                   # after the last match
            times[i] = times[last] + 3.0 * (i - last) if final else 1e9 + i
        for i in range(1, n):                          # keep strictly increasing
            if times[i] <= times[i - 1]:
                times[i] = times[i - 1] + 0.01
        return [Line(t, x) for t, x in zip(times, self.texts)]
