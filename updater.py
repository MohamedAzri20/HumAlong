"""Check GitHub for a newer HumAlong and install it (installed app only).

The newest release is read from GitHub's public API (no login). Updating downloads the new
HumAlong-Setup-x.y.z.exe to the temp folder, starts it silently and closes HumAlong; the
installer replaces the program files and starts HumAlong again. Settings, saved lyrics and
the GPU pack live in %APPDATA%\\HumAlong, so they are kept.
"""
import json
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

from paths import VERSION

REPO = "MohamedAzri20/HumAlong"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"
UA = f"HumAlong/{VERSION} (update check)"


def _vtuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3])


def newer_than_current(v):
    return _vtuple(v) > _vtuple(VERSION)


def latest():
    """{'version', 'notes', 'url' (installer), 'size', 'page'} of the newest release."""
    req = urllib.request.Request(API, headers={"User-Agent": UA,
                                              "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        d = json.loads(r.read().decode("utf-8"))
    asset = next((a for a in d.get("assets", [])
                  if a["name"].lower().startswith("humalong-setup") and a["name"].lower().endswith(".exe")),
                 None)
    return {"version": d.get("tag_name", "").lstrip("v"),
            "notes": (d.get("body") or "").strip(),
            "url": asset["browser_download_url"] if asset else None,
            "size": int(asset["size"]) if asset else 0,
            "page": d.get("html_url") or RELEASES_PAGE}


def download(info, progress=lambda done, total: None):
    """Download the installer; returns its path."""
    target = Path(tempfile.gettempdir()) / f"HumAlong-Setup-{info['version']}.exe"
    req = urllib.request.Request(info["url"], headers={"User-Agent": UA})
    total, done = info["size"] or 1, 0
    part = target.with_suffix(".part")
    with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as f:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            progress(done, total)
    if info["size"] and part.stat().st_size != info["size"]:
        part.unlink(missing_ok=True)
        raise RuntimeError("the download was incomplete")
    part.replace(target)
    return target


def run_installer(path):
    """Start the installer invisibly (no wizard, no progress window); the caller quits HumAlong
    right after, and the installer reopens it when it's done."""
    flags = 0x00000008 | 0x00000200 if sys.platform == "win32" else 0   # DETACHED | NEW_GROUP
    subprocess.Popen([str(path), "/VERYSILENT", "/SP-", "/SUPPRESSMSGBOXES", "/NORESTART",
                      "/CLOSEAPPLICATIONS"], creationflags=flags, close_fds=True)
