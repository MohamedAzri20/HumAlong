"""Find synced lyrics: sidecar .lrc file, local cache, then LRCLIB (free, no key).

Also cleans messy YouTube / file-name titles into something searchable.
"""
import hashlib
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from paths import CACHE, VERSION

API = "https://lrclib.net/api"
UA = f"HumAlong/{VERSION} (https://github.com/MohamedAzri20/HumAlong)"

AUDIO_EXTS = {".mp3", ".m4a", ".aac", ".flac", ".wav", ".ogg", ".opus", ".wma", ".webm",
              ".mp4", ".mkv", ".mov", ".avi"}

# Bracketed bits on YouTube titles / file names that are not part of the song name
NOISE = re.compile(
    r"official|video|audio|lyric|lyrical|visuali[sz]er|\bmv\b|m/v|\bhd\b|\bhq\b|\b4k\b|\b8k\b|"
    r"full song|video song|remaster|explicit|\bclean\b|from\s|\bost\b|soundtrack|teaser|"
    r"promo|\bfull\b|\bsong\b|bass boosted|slowed|reverb|sped up|nightcore|\b\d{3,4}p\b",
    re.I)
BRACKETS = re.compile(r"\s*[\(\[\{【「『](.*?)[\)\]\}】」』]\s*")
FEAT = re.compile(r"\s+(?:ft\.?|feat\.?|featuring)\s+.*$", re.I)


# ---------------------------------------------------------------- titles

def clean_title(title, artist="", split=True):
    """Return (title, artist) cleaned for searching.
    'Artist - Song (Official Video) | Label 4K' -> ('Song', 'Artist').
    split=False (Spotify): the artist is already right and " - " only starts a version
    note like "- Remastered 2011" or "- From 'Leo'", so the part after it is dropped."""
    t = (title or "").strip()
    a = (artist or "").strip()
    t = re.split(r"\s+[|｜]\s+|\s+//\s+", t)[0]            # drop "| Label | Movie" tails
    t = BRACKETS.sub(lambda m: " " if NOISE.search(m.group(1)) else m.group(0), t)
    jp = re.search(r"[「『](.+?)[」』]", t)                   # YOASOBI「アイドル」 style
    if jp:
        before = t[:jp.start()].strip()
        t, a = jp.group(1).strip(), before or a
    t = re.sub(r"\s+(?:official\s+)?(?:music\s+)?(?:lyrics?\s+|lyrical\s+)?(?:video|audio|mv|m/v)\s*$",
               "", t, flags=re.I)
    if " - " in t:                                          # "Artist - Song" or "Song - Full Song"
        left, right = (x.strip() for x in t.split(" - ", 1))
        if left and right:
            if not split or (NOISE.search(right) and len(right.split()) <= 4):
                t = left
            else:
                a, t = left, right
    t = FEAT.sub("", t).strip(" -_.")
    a = re.sub(r"\s*-\s*Topic$|VEVO$|\s*Official$", "", a, flags=re.I).strip()
    a = FEAT.sub("", a)
    a = re.split(r",|&|/| x | and ", a)[0].strip() if a else a   # first artist is enough
    return re.sub(r"\s{2,}", " ", t).strip(), a


def read_tags(path):
    """{'title','artist','album','duration'} from the file's tags, falling back to its name."""
    p = Path(path)
    info = {"title": "", "artist": "", "album": "", "duration": None}
    try:
        import mutagen
        f = mutagen.File(str(p), easy=True)
        if f is not None:
            if getattr(f, "info", None) and getattr(f.info, "length", None):
                info["duration"] = float(f.info.length)
            tags = f.tags or {}
            for key in ("title", "artist", "album"):
                v = tags.get(key)
                if v:
                    info[key] = str(v[0] if isinstance(v, list) else v).strip()
    except Exception:
        pass
    if not info["title"]:
        stem = re.sub(r"^\d{1,3}[\s.\-_]+", "", p.stem).replace("_", " ")   # "01 - Song"
        t, a = clean_title(stem, info["artist"])
        info["title"], info["artist"] = t, info["artist"] or a
    else:
        info["title"], _ = clean_title(info["title"])
    return info


# ---------------------------------------------------------------- LRCLIB

def _get(endpoint, params, timeout=10):
    url = f"{API}/{endpoint}?" + urllib.parse.urlencode({k: v for k, v in params.items() if v})
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def _norm(s):
    return re.sub(r"[^\w]+", "", (s or "").lower())


def _title_ok(a, b):
    """Same song name? Allows extra bits like "(Remastered)" on either side."""
    from difflib import SequenceMatcher
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return False
    return a == b or a in b or b in a or SequenceMatcher(None, a, b).ratio() >= 0.82


def _pick(results, title, artist, duration, strict_duration=True):
    """Best result with synced lyrics, or None. A result must have the right song name and
    either the right artist or (when we know it) almost exactly the right length, because a
    wrong song's lyrics are worse than none."""
    best, best_score = None, None
    for r in results or []:
        if not r.get("syncedLyrics") or not _title_ok(r.get("trackName"), title):
            continue
        diff = None
        if duration and r.get("duration"):
            diff = abs(float(r["duration"]) - duration)
            if strict_duration and diff > 20:      # different version / edit of the song
                continue
        artist_ok = not artist or _norm(artist) in _norm(r.get("artistName")) \
            or _norm(r.get("artistName")) in _norm(artist)
        if not artist_ok and not (diff is not None and diff <= 6):
            continue
        score = (diff if diff is not None else 10) + (0 if _norm(r.get("trackName")) == _norm(title) else 4) \
            + (0 if artist_ok else 6)
        if best_score is None or score < best_score:
            best, best_score = r, score
    return best


def _title_variants(title):
    """'Awakened (Solo Leveling) (feat. X)' -> ['Awakened (Solo Leveling)', 'Awakened']"""
    out = []
    for t in (title,
              re.sub(r"\s*[\(\[][^\)\]]*(?:feat|ft\.|prod|with )[^\)\]]*[\)\]]", "", title, flags=re.I),
              re.sub(r"\s*[\(\[].*?[\)\]]", "", title),
              title.split(" - ")[0]):
        t = re.sub(r"\s{2,}", " ", t).strip(" -")
        if t and t not in out:
            out.append(t)
    return out


def search_lrclib(title, artist="", album="", duration=None, strict_duration=True):
    """Return (lrc_text, description) or None.
    strict_duration=False (YouTube): the video can be longer than the song (intros), so the
    length only helps rank results instead of ruling them out."""
    if not title:
        return None
    if artist and duration and strict_duration:
        r = _get("get", {"track_name": title, "artist_name": artist, "album_name": album,
                         "duration": int(round(duration))})
        if r and r.get("syncedLyrics"):
            return r["syncedLyrics"], f"{r.get('artistName')} – {r.get('trackName')}"
    seen = set()
    for t in _title_variants(title):
        tries = []
        if artist:
            tries.append({"track_name": t, "artist_name": artist})
            tries.append({"q": f"{artist} {t}"})
        tries.append({"q": t})
        for params in tries:
            key = tuple(sorted(params.items()))
            if key in seen:
                continue
            seen.add(key)
            hit = _pick(_get("search", params), t, artist, duration, strict_duration)
            if hit:
                return hit["syncedLyrics"], f"{hit.get('artistName')} – {hit.get('trackName')}"
    return None


# ---------------------------------------------------------------- cache

def song_key(title, artist):
    return hashlib.sha1(f"{_norm(artist)}|{_norm(title)}".encode()).hexdigest()[:16]


def cache_load(key):
    p = CACHE / f"{key}.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def cache_save(key, **fields):
    CACHE.mkdir(parents=True, exist_ok=True)
    data = cache_load(key) or {}
    data.update(fields)
    (CACHE / f"{key}.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def sidecar_lrc(path):
    """A .lrc file with the same name next to the song always wins (lets you fix lyrics by hand)."""
    p = Path(path).with_suffix(".lrc")
    if p.is_file():
        for enc in ("utf-8-sig", "utf-16", "cp1252"):
            try:
                return p.read_text(encoding=enc)
            except Exception:
                continue
    return None
