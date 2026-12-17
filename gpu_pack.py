"""Optional NVIDIA GPU pack for the installed app (~1.3 GB, downloaded only if the user agrees).

Whisper runs on the CPU out of the box. If the PC has an NVIDIA card, HumAlong can download
NVIDIA's cuBLAS / cuDNN libraries from PyPI (the same files setup.bat installs with pip),
unpack only their DLLs into %APPDATA%\\HumAlong\\gpu, and Whisper then runs on the GPU.
"""
import json
import os
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from paths import GPU_DIR

UA = "HumAlong (GPU pack download)"
# (PyPI package, required major version or None for the newest)
PACKAGES = [("nvidia-cublas-cu12", None), ("nvidia-cudnn-cu12", "9"), ("nvidia-cuda-nvrtc-cu12", None)]
DONE_MARK = GPU_DIR / "installed.txt"


def has_nvidia_driver():
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        ctypes.WinDLL("nvcuda.dll")
        return True
    except OSError:
        return False


def installed():
    return DONE_MARK.is_file()


def add_to_path():
    """Let ctranslate2 find the unpacked DLLs. Safe to call more than once."""
    if sys.platform != "win32" or not GPU_DIR.is_dir():
        return
    for d in sorted({p.parent for p in GPU_DIR.rglob("*.dll")}):
        try:
            os.add_dll_directory(str(d))
        except Exception:
            pass
        if str(d) not in os.environ.get("PATH", ""):
            os.environ["PATH"] = str(d) + os.pathsep + os.environ.get("PATH", "")


def _json(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def _vkey(v):
    parts = []
    for p in v.split("."):
        parts.append(int(p) if p.isdigit() else -1)     # pre-releases sort low
    return parts


def _wheel(pkg, major):
    """(url, size) of the newest Windows x64 wheel, optionally limited to one major version."""
    data = _json(f"https://pypi.org/pypi/{pkg}/json")
    versions = [v for v in data["releases"] if all(p.isdigit() for p in v.split("."))]
    if major:
        versions = [v for v in versions if v.split(".")[0] == major]
    for v in sorted(versions, key=_vkey, reverse=True):
        for f in data["releases"][v]:
            if f["filename"].endswith("win_amd64.whl") and not f.get("yanked"):
                return f["url"], int(f.get("size") or 0)
    raise RuntimeError(f"No Windows download found for {pkg}")


def download(progress=lambda done, total: None, cancelled=lambda: False):
    """Download and unpack the GPU pack. progress(bytes_done, bytes_total)."""
    wheels = [_wheel(p, m) for p, m in PACKAGES]
    total = sum(s for _, s in wheels) or 1
    done = 0
    GPU_DIR.mkdir(parents=True, exist_ok=True)
    tmpdir = Path(tempfile.mkdtemp(prefix="humalong-gpu-"))
    try:
        for (url, _size), (pkg, _m) in zip(wheels, PACKAGES):
            whl = tmpdir / url.rsplit("/", 1)[-1]
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r, open(whl, "wb") as f:
                while True:
                    if cancelled():
                        raise RuntimeError("cancelled")
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    progress(done, total)
            out = GPU_DIR / pkg
            with zipfile.ZipFile(whl) as z:
                for name in z.namelist():
                    # Only the DLLs: nvidia/<lib>/bin/*.dll
                    if name.lower().endswith(".dll") and "/bin/" in name:
                        target = out / Path(name).name
                        target.parent.mkdir(parents=True, exist_ok=True)
                        with z.open(name) as src, open(target, "wb") as dst:
                            shutil.copyfileobj(src, dst)
            whl.unlink(missing_ok=True)
        DONE_MARK.write_text("ok\n", encoding="utf-8")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    add_to_path()
