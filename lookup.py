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

API = "https://lrclib.net/api"
UA = "HumAlong/1.0 (personal sing-along desktop app)"
DATA = Path(__file__).resolve().parent / "data"
CACHE = DATA / "cache"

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


def _pick(results, title, artist, duration):
    best, best_score = None, None
    for r in results or []:
        if not r.get("syncedLyrics"):
            continue
        score = 0.0
        if duration and r.get("duration"):
            diff = abs(float(r["duration"]) - duration)
            if diff > 20:          # different version / edit of the song
                continue
            score += diff
        if _norm(r.get("trackName")) != _norm(title):
            score += 8
        if artist and _norm(artist) not in _norm(r.get("artistName")):
            score += 5
        if best_score is None or score < best_score:
            best, best_score = r, score
    return best


def search_lrclib(title, artist="", album="", duration=None):
    """Return (lrc_text, description) or None."""
    if not title:
        return None
    if artist and duration:
        r = _get("get", {"track_name": title, "artist_name": artist, "album_name": album,
                         "duration": int(round(duration))})
        if r and r.get("syncedLyrics"):
            return r["syncedLyrics"], f"{r.get('artistName')} – {r.get('trackName')}"
    tries = []
    if artist:
        tries.append({"track_name": title, "artist_name": artist})
        tries.append({"q": f"{artist} {title}"})
    tries.append({"q": title})
    for params in tries:
        hit = _pick(_get("search", params), title, artist, duration)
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
