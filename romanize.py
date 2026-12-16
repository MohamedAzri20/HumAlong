"""Turn lyrics into English letters (transliteration, not translation), offline.

Tamil uses our own casual "Tanglish" rules (kaadhal, not kātal). Other Indian scripts use
indic_transliteration, Japanese pykakasi, Korean korean_romanizer, Chinese pypinyin, and
anything else anyascii. Each library is optional: if one is missing we fall back to anyascii.
"""
import re
import unicodedata

# ---------------------------------------------------------------- script detection

RANGES = [
    ("tamil", 0x0B80, 0x0BFF), ("devanagari", 0x0900, 0x097F), ("bengali", 0x0980, 0x09FF),
    ("gurmukhi", 0x0A00, 0x0A7F), ("gujarati", 0x0A80, 0x0AFF), ("oriya", 0x0B00, 0x0B7F),
    ("telugu", 0x0C00, 0x0C7F), ("kannada", 0x0C80, 0x0CFF), ("malayalam", 0x0D00, 0x0D7F),
    ("kana", 0x3040, 0x30FF), ("kana", 0x31F0, 0x31FF), ("kana", 0xFF66, 0xFF9F),
    ("han", 0x4E00, 0x9FFF), ("han", 0x3400, 0x4DBF),
    ("hangul", 0xAC00, 0xD7AF), ("hangul", 0x1100, 0x11FF), ("hangul", 0x3130, 0x318F),
]


def script_of(ch):
    o = ord(ch)
    if o < 0x0250:
        return "latin"
    for name, lo, hi in RANGES:
        if lo <= o <= hi:
            return name
    if unicodedata.category(ch).startswith(("M",)):
        return "mark"
    return "other"


def _runs(text, japanese=False):
    """Split text into (script, chunk) runs. Spaces/punctuation stay with the run they're in.
    In a Japanese song kanji and kana form one run, so words like 見ていた read correctly."""
    runs = []
    for ch in text:
        s = script_of(ch)
        if japanese and s in ("kana", "han"):
            s = "japanese"
        if s == "mark" and runs:
            s = runs[-1][0]
        if not ch.isalnum() and s in ("latin", "other") and runs and runs[-1][0] != "latin":
            s = runs[-1][0]                         # keep "காதல் நீ" as one Tamil run
        if runs and runs[-1][0] == s:
            runs[-1][1] += ch
        else:
            runs.append([s, ch])
    return runs


# ---------------------------------------------------------------- Tamil (casual Tanglish)

T_VOWELS = {"அ": "a", "ஆ": "aa", "இ": "i", "ஈ": "ee", "உ": "u", "ஊ": "oo", "எ": "e",
            "ஏ": "e", "ஐ": "ai", "ஒ": "o", "ஓ": "o", "ஔ": "au"}
T_SIGNS = {"ா": "aa", "ி": "i", "ீ": "ee", "ு": "u", "ூ": "oo",
           "ெ": "e", "ே": "e", "ை": "ai", "ொ": "o", "ோ": "o",
           "ௌ": "au", "்": ""}            # last one is the pulli (no vowel)
T_CONS = set("கஙசஞடணதநபமயரலவழளறனஜஷஸஹஶ")
NASALS = set("ஙஞணநமன")
SIMPLE = {"ங": "n", "ண": "n", "ந": "n", "ம": "m", "ய": "y", "ர": "r", "ல": "l", "வ": "v",
          "ழ": "zh", "ள": "l", "ன": "n", "ஜ": "j", "ஷ": "sh", "ஸ": "s", "ஹ": "h", "ஶ": "sh"}


def _tamil_tokens(text):
    """[(consonant or None, vowel)] per syllable; non-Tamil chars come through as (None, None, ch)."""
    toks, i = [], 0
    while i < len(text):
        ch = text[i]
        if ch in T_CONS:
            v = "a"
            if i + 1 < len(text) and text[i + 1] in T_SIGNS:
                v = T_SIGNS[text[i + 1]]
                i += 1
            toks.append((ch, v, None))
        elif ch in T_VOWELS:
            toks.append((None, T_VOWELS[ch], None))
        elif ch == "ஃ":
            toks.append((None, "", "h"))
        else:
            toks.append((None, None, ch))
        i += 1
    return toks


def _tamil_cons(c, prev, nxt, v):
    pulli = v == ""
    gem_first = pulli and nxt is not None and nxt[0] == c
    gem_second = prev is not None and prev[0] == c and prev[1] == ""
    after = prev[0] if prev is not None and prev[1] == "" else None      # consonant cluster
    vowel_before = prev is not None and prev[1] not in ("", None)
    if c in SIMPLE:
        return SIMPLE[c]
    if c == "ஞ":
        return "n" if nxt is not None and nxt[0] == "ச" else "nj"
    if c == "க":
        if gem_first or gem_second:
            return "k"
        return "g" if after == "ங" or vowel_before else "k"
    if c == "ச":
        if gem_first:
            return ""
        if gem_second:
            return "ch"
        if after == "ஞ":
            return "j"
        return "s"
    if c == "ட":
        if gem_first or gem_second:
            return "t"
        return "d" if after == "ண" or vowel_before else "t"
    if c == "த":
        if gem_first or gem_second:
            return "th"
        return "dh" if after == "ந" or vowel_before else "th"
    if c == "ப":
        if gem_first or gem_second:
            return "p"
        return "b" if after in NASALS or vowel_before else "p"
    if c == "ற":
        if gem_first:
            return "t"
        if after == "ன":
            return "dr"
        return "r"
    return ""


def tamil_to_tanglish(text):
    out, toks = [], _tamil_tokens(text)
    prev = None
    for i, (c, v, lit) in enumerate(toks):
        if lit is not None:
            out.append(lit)
            prev = None if not lit.isalnum() else prev
            continue
        nxt = toks[i + 1] if i + 1 < len(toks) and toks[i + 1][2] is None else None
        if c is None:
            out.append(v)
        else:
            out.append(_tamil_cons(c, prev, nxt, v) + v)
        prev = (c, v)
    return "".join(out)


# ---------------------------------------------------------------- other scripts

_INDIC = {"devanagari": "DEVANAGARI", "bengali": "BENGALI", "gurmukhi": "GURMUKHI",
          "gujarati": "GUJARATI", "oriya": "ORIYA", "telugu": "TELUGU",
          "kannada": "KANNADA", "malayalam": "MALAYALAM"}
_SCHWA_DROP = {"devanagari", "bengali", "gurmukhi", "gujarati"}   # "pyaar", not "pyaara"


def _plain(s):
    s = s.replace("ś", "sh").replace("ṣ", "sh").replace("ṛ", "ri").replace("ṝ", "ri")
    s = s.replace("ā", "aa").replace("ī", "ee").replace("ū", "oo").replace("ṃ", "m")
    s = re.sub(r"ch|c", lambda m: "chh" if m.group() == "ch" else "ch", s)
    s = unicodedata.normalize("NFD", s)
    return "".join(ch for ch in s if not unicodedata.combining(ch))


def _indic(chunk, script):
    try:
        from indic_transliteration import sanscript
    except ImportError:
        return _anyascii(chunk)
    src = getattr(sanscript, _INDIC[script])
    words = re.split(r"(\s+)", chunk)
    out = []
    for w in words:
        if not w.strip():
            out.append(w)
            continue
        r = _plain(sanscript.transliterate(w, src, sanscript.IAST))
        last = w.rstrip(".,!?;:'\"-")[-1:] if w.strip() else ""
        if (script in _SCHWA_DROP and last and unicodedata.category(last) == "Lo"
                and len(w) > 1 and r.endswith("a") and not r.endswith("aa")):
            r = r[:-1]
        elif script in _SCHWA_DROP and r.endswith("aa") and len(r) > 3:
            r = r[:-1]                              # "tera", "mera" read better than "teraa"
        if script == "bengali":
            r = r.replace("v", "b")                 # Bengali ব is spoken "b"
        out.append(r)
    return "".join(out)


_kks = None


def _japanese(chunk):
    global _kks
    try:
        import pykakasi
    except ImportError:
        return _anyascii(chunk)
    if _kks is None:
        _kks = pykakasi.kakasi()
    parts = [p["hepburn"] for p in _kks.convert(chunk)]
    return " ".join(p.strip() for p in parts if p.strip())


def _korean(chunk):
    try:
        from korean_romanizer.romanizer import Romanizer
        return Romanizer(chunk).romanize()
    except Exception:
        return _anyascii(chunk)


def _chinese(chunk):
    try:
        from pypinyin import lazy_pinyin, Style
        return " ".join(p for p in lazy_pinyin(chunk, style=Style.TONE) if p.strip())
    except Exception:
        return _anyascii(chunk)


def _anyascii(chunk):
    try:
        from anyascii import anyascii
        return anyascii(chunk)
    except ImportError:
        return chunk


# ---------------------------------------------------------------- public

def romanize_line(text, japanese=False):
    out = []
    for script, chunk in _runs(text, japanese):
        if script == "latin":
            out.append(chunk)
        elif script == "tamil":
            out.append(tamil_to_tanglish(chunk))
        elif script in _INDIC:
            out.append(_indic(chunk, script))
        elif script in ("kana", "japanese"):
            out.append(_japanese(chunk))
        elif script == "han":
            out.append(_chinese(chunk))
        elif script == "hangul":
            out.append(_korean(chunk))
        else:
            out.append(_anyascii(chunk))
    return re.sub(r"\s{2,}", " ", "".join(out)).strip()


def romanize_lines(texts):
    """Romanise a whole song. Any kana anywhere means kanji lines are read as Japanese."""
    japanese = any(script_of(ch) == "kana" for t in texts for ch in t)
    return [romanize_line(t, japanese) if t else t for t in texts]
