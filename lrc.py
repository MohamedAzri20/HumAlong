"""LRC lyrics: parse, write, and find the line for a moment in the song."""
import re
from bisect import bisect_right
from dataclasses import dataclass

TIME_TAG = re.compile(r"\[(\d{1,3}):(\d{1,2}(?:[.:]\d{1,3})?)\]")
WORD_TAG = re.compile(r"<\d{1,3}:\d{1,2}(?:[.:]\d{1,3})?>")   # enhanced LRC word timings
OFFSET_TAG = re.compile(r"^\s*\[offset:\s*([+-]?\d+)\s*\]", re.I)


@dataclass
class Line:
    t: float      # start time in seconds
    text: str     # "" marks an instrumental gap


def _secs(mm, ss):
    return int(mm) * 60 + float(ss.replace(":", "."))


def parse_lrc(text):
    """Return a time-sorted list of Line. Handles [00:12.34], several tags on one line
    (repeated chorus), enhanced word tags and the [offset:] header."""
    lines, offset = [], 0.0
    for raw in (text or "").splitlines():
        m = OFFSET_TAG.match(raw)
        if m:
            offset = int(m.group(1)) / 1000.0
            continue
        pos, times = 0, []
        while True:
            m = TIME_TAG.match(raw, pos)
            if not m:
                break
            times.append(_secs(m.group(1), m.group(2)))
            pos = m.end()
        if not times:
            continue          # metadata ([ar:], [ti:] ...) or junk
        lyric = WORD_TAG.sub("", raw[pos:]).strip()
        for t in times:
            lines.append(Line(max(0.0, t - offset), lyric))   # +offset = lyrics come sooner
    lines.sort(key=lambda l: l.t)
    return lines


def to_lrc(lines, title="", artist=""):
    out = []
    if artist:
        out.append(f"[ar:{artist}]")
    if title:
        out.append(f"[ti:{title}]")
    for l in lines:
        cs = int(round(l.t * 100))
        out.append(f"[{cs // 6000:02d}:{(cs // 100) % 60:02d}.{cs % 100:02d}]{l.text}")
    return "\n".join(out) + "\n"


def index_at(times, pos):
    """Index of the line being sung at `pos` seconds, or -1 before the first line."""
    return bisect_right(times, pos) - 1


def is_latin_only(lines):
    """True when no line has letters outside basic/extended Latin, so romanising is pointless."""
    for l in lines:
        for ch in l.text:
            if ch.isalpha() and ord(ch) > 0x024F:
                return False
    return True
