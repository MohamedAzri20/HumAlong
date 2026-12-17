"""Write lyrics out of the song itself with faster-whisper, for songs LRCLIB doesn't have.

Runs on the NVIDIA GPU when the CUDA libraries are installed (setup.bat asks), else on the CPU
with a smaller model. The model downloads once on first use.
"""
import os
import subprocess
import sys
import threading
from pathlib import Path

from lrc import Line

GPU_MODEL = "large-v3-turbo"   # same model Quiet Recorder uses, so it's already downloaded (shared cache)
CPU_MODEL = "small"        # large-v3 on a CPU would take longer than the song itself
CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

# Whisper invents these during instrumentals; never show them as lyrics
JUNK = ("thank you for watching", "thanks for watching", "subscribe", "subtitles by",
        "amara.org", "please like", "www.", ".com", "transcribed by", "copyright")

_models = {}
_lock = threading.Lock()


def _add_cuda_dlls():
    """Let ctranslate2 find cuBLAS/cuDNN installed with pip (requirements-gpu.txt)."""
    if sys.platform != "win32":
        return
    try:
        import nvidia
    except ImportError:
        return
    for base in list(getattr(nvidia, "__path__", [])):
        for sub in ("cublas", "cudnn", "cuda_runtime", "cuda_nvrtc"):
            b = Path(base) / sub / "bin"
            if b.is_dir():
                try:
                    os.add_dll_directory(str(b))
                except Exception:
                    pass
                os.environ["PATH"] = str(b) + os.pathsep + os.environ.get("PATH", "")


_add_cuda_dlls()
try:                                   # installed app: GPU pack downloaded from inside HumAlong
    import gpu_pack
    gpu_pack.add_to_path()
except Exception:
    pass


def find_ffmpeg():
    import shutil
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def load_audio(path):
    """Decode any audio/video file to 16 kHz mono float32 with ffmpeg."""
    import numpy as np
    ff = find_ffmpeg()
    if not ff:
        raise RuntimeError("ffmpeg not found. Run setup.bat again.")
    r = subprocess.run([ff, "-nostdin", "-v", "error", "-i", str(path), "-vn", "-ac", "1",
                        "-ar", "16000", "-f", "f32le", "-"],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=CREATE_NO_WINDOW)
    if r.returncode != 0:
        raise RuntimeError("Couldn't read the audio: " + r.stderr.decode("utf-8", "replace")[-300:])
    return np.frombuffer(r.stdout, dtype=np.float32)


def get_model(status=lambda s: None):
    """(model, device). GPU first; any CUDA problem falls back to the CPU."""
    from faster_whisper import WhisperModel
    with _lock:
        if "gpu" in _models:
            return _models["gpu"], "GPU"
        if "cpu" in _models:
            return _models["cpu"], "CPU"
        try:
            status(f"Loading Whisper {GPU_MODEL} on the GPU…")
            m = WhisperModel(GPU_MODEL, device="cuda", compute_type="int8_float16")
            _models["gpu"] = m
            return m, "GPU"
        except Exception:
            _gpu_failed[0] = True
            status(f"No usable GPU, loading Whisper {CPU_MODEL} on the CPU…")
            m = WhisperModel(CPU_MODEL, device="cpu", compute_type="int8",
                             cpu_threads=max(2, (os.cpu_count() or 4) // 2))
            _models["cpu"] = m
            return m, "CPU"


LIVE_CPU_MODEL = "base"    # live listening has to keep up with the song on a CPU
_gpu_failed = [False]


def get_live_model(status=lambda s: None):
    """Model for live listening: the GPU model if the GPU works, else a small fast CPU model."""
    from faster_whisper import WhisperModel
    with _lock:
        if "gpu" in _models:
            return _models["gpu"], "GPU"
        if not _gpu_failed[0]:
            try:
                status(f"Loading Whisper {GPU_MODEL} on the GPU…")
                _models["gpu"] = WhisperModel(GPU_MODEL, device="cuda", compute_type="int8_float16")
                return _models["gpu"], "GPU"
            except Exception:
                _gpu_failed[0] = True
        if "live" not in _models:
            status(f"Loading Whisper {LIVE_CPU_MODEL} on the CPU…")
            _models["live"] = WhisperModel(LIVE_CPU_MODEL, device="cpu", compute_type="int8",
                                           cpu_threads=max(2, (os.cpu_count() or 4) // 2))
        return _models["live"], "CPU"


def _split(words, max_words=9, gap=0.7):
    """Break a Whisper segment into singable lines at pauses or every few words."""
    lines, cur = [], []
    for w in words:
        if cur and (len(cur) >= max_words or w.start - cur[-1].end > gap):
            lines.append(cur)
            cur = []
        cur.append(w)
    if cur:
        lines.append(cur)
    return [Line(ws[0].start, "".join(x.word for x in ws).strip()) for ws in lines]


def transcribe(path, progress=lambda frac: None, status=lambda s: None, cancelled=lambda: False):
    """Return (lines, language). Adds an empty line after each pause so old lines don't linger."""
    audio = load_audio(path)
    duration = max(1.0, len(audio) / 16000)
    model, device = get_model(status)
    status(f"Listening to the song on the {device}…")
    segments, info = model.transcribe(
        audio, beam_size=5, word_timestamps=True,
        condition_on_previous_text=False,          # stops the "same line forever" loops in music
        vad_filter=True, vad_parameters={"threshold": 0.3, "min_silence_duration_ms": 1000},
        no_speech_threshold=0.6)
    lines, last_end = [], None
    for seg in segments:
        if cancelled():
            raise RuntimeError("cancelled")
        progress(min(1.0, seg.end / duration))
        text = seg.text.strip()
        if not text or any(j in text.lower() for j in JUNK):
            continue
        if seg.no_speech_prob > 0.6 and seg.avg_logprob < -1.0:
            continue
        if last_end is not None and seg.start - last_end > 2.5:
            lines.append(Line(last_end + 0.5, ""))      # instrumental gap
        lines.extend(_split(seg.words) if seg.words else [Line(seg.start, text)])
        last_end = seg.end
    return lines, info.language
