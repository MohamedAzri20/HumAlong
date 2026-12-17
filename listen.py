"""🎤 Listen: record a few seconds, ask AudD which song it is and where in the song we are.

Sources: the default microphone (songs playing around you) or the PC's own sound output
(WASAPI loopback, for apps that don't tell Windows what they're playing).
Recording happens only when the user presses Listen; nothing listens in the background.
"""
import io
import json
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
import wave

from paths import VERSION

SR = 44100
CLIP_SECONDS = 10
AUDD_URL = "https://api.audd.io/"
AUDD_SIGNUP = "https://dashboard.audd.io/"
UA = f"HumAlong/{VERSION} (listen)"


class ListenError(Exception):
    pass


def record(source="mic", seconds=CLIP_SECONDS, progress=lambda left: None, cancelled=lambda: False):
    """Record mono audio. Returns (int16 PCM bytes, monotonic time of the first sample, peak 0..1)."""
    import numpy as np
    # soundcard starts Windows audio (COM) for the thread that first imports it; later
    # threads need their own start (S_FALSE "already started" is fine).
    import soundcard as sc
    try:
        if sys.platform == "win32":
            import ctypes
            ctypes.windll.ole32.CoInitializeEx(None, 0)
        if source == "pc":
            dev = sc.get_microphone(id=str(sc.default_speaker().name), include_loopback=True)
            channels = 2
        else:
            dev = sc.default_microphone()
            channels = 1
    except Exception as e:
        raise ListenError(("No sound output found" if source == "pc" else "No microphone found")
                          + f" ({e})")

    chunks, got, need = [], 0, SR * seconds
    t0 = None
    with dev.recorder(samplerate=SR, channels=channels, blocksize=1024) as rec:
        start = time.monotonic()
        last_tick = -1
        while got < need:
            if cancelled():
                raise ListenError("cancelled")
            data = rec.record(numframes=1024)
            now = time.monotonic()
            if data is not None and len(data):
                if t0 is None:
                    t0 = now - len(data) / SR
                mono = data.mean(axis=1) if data.ndim == 2 else data
                chunks.append(mono.astype("float32"))
                got += len(mono)
            elif source == "pc" and now - start > seconds + 2:
                break                    # loopback gives nothing while the PC is silent
            left = max(0, int(seconds - (now - start)))
            if left != last_tick:
                last_tick = left
                progress(left)
    if not chunks:
        raise ListenError("Nothing is playing on this PC right now." if source == "pc"
                          else "The microphone didn't pick up anything.")
    audio = np.concatenate(chunks)[:need]
    peak = float(np.abs(audio).max()) if len(audio) else 0.0
    if peak < 0.01:
        raise ListenError("It's too quiet to hear a song. Turn the music up or move closer."
                          if source == "mic" else "The PC sound is silent right now.")
    pcm = (np.clip(audio / max(peak, 0.3), -1, 1) * 32767).astype("<i2").tobytes()
    return pcm, t0 if t0 is not None else time.monotonic(), peak


def to_wav(pcm):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm)
    return buf.getvalue()


def _timecode(tc):
    """'01:12' or '00:01:12' -> seconds."""
    parts = [float(p) for p in re.findall(r"\d+(?:\.\d+)?", tc or "")]
    secs = 0.0
    for p in parts:
        secs = secs * 60 + p
    return secs


def identify(wav_bytes, token):
    """{'title','artist','album','position'} or None when AudD doesn't know the song."""
    boundary = uuid.uuid4().hex
    body = io.BytesIO()
    for name, value in (("api_token", token), ("return", "")):
        body.write(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n"
                   f"{value}\r\n".encode())
    body.write(f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"clip.wav\"\r\n"
               "Content-Type: audio/wav\r\n\r\n".encode())
    body.write(wav_bytes)
    body.write(f"\r\n--{boundary}--\r\n".encode())
    req = urllib.request.Request(AUDD_URL, data=body.getvalue(), method="POST",
                                 headers={"User-Agent": UA,
                                          "Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            d = json.loads(r.read().decode("utf-8"))
    except urllib.error.URLError as e:
        raise ListenError(f"Couldn't reach AudD (offline?): {e}")
    if d.get("status") == "error":
        err = d.get("error") or {}
        code = err.get("error_code")
        msg = err.get("error_message") or "unknown error"
        if code in (900, 901):
            raise ListenError("Your AudD key isn't valid or has no requests left. "
                              "Check it with 🎤 ▾ → AudD key…")
        raise ListenError(f"AudD error {code}: {msg}")
    res = d.get("result")
    if not res:
        return None
    if isinstance(res, list):
        res = res[0]
    return {"title": res.get("title") or "", "artist": res.get("artist") or "",
            "album": res.get("album") or "", "position": _timecode(res.get("timecode"))}
