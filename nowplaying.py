"""What's playing in Spotify / YouTube right now, read from Windows' media controls.

This is the same info the volume pop-up shows: title, artist, play position and play/pause.
No logins or API keys. Works for the Spotify desktop app and YouTube in Chrome, Edge or Brave.
"""
import asyncio
import time
from datetime import datetime, timedelta, timezone

from PySide6.QtCore import QThread, Signal

PLAYING = 4   # GlobalSystemMediaTransportControlsSessionPlaybackStatus.PLAYING

APP_NAMES = {"spotify": "Spotify", "chrome": "Chrome", "msedge": "Edge", "brave": "Brave",
             "firefox": "Firefox", "opera": "Opera", "vivaldi": "Vivaldi"}


def _secs(v):
    if v is None:
        return 0.0
    if isinstance(v, timedelta):
        return v.total_seconds()
    if hasattr(v, "duration"):                   # older projections: TimeSpan(duration=100ns ticks)
        return v.duration / 1e7
    try:
        return float(v) / 1e7
    except Exception:
        return 0.0


def _when(v):
    """Windows DateTime -> aware UTC datetime, or None when the app never set it."""
    if v is None:
        return None
    if isinstance(v, datetime):
        d = v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    elif hasattr(v, "universal_time"):            # 100ns ticks since 1601-01-01
        d = datetime(1601, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=v.universal_time / 10)
    else:
        return None
    return d if d.year >= 2000 else None


def _enum(v):
    return int(getattr(v, "value", v))


def app_label(app_id):
    low = (app_id or "").lower()
    for key, name in APP_NAMES.items():
        if key in low:
            return name
    return app_id or "Unknown app"


class NowPlaying(QThread):
    """Polls a few times a second and emits a dict:
    {app, title, artist, album, duration, position, playing} or {} when nothing is playing."""
    update = Signal(dict)
    failed = Signal(str)

    def __init__(self, interval=0.35):
        super().__init__()
        self.interval = interval
        self._stop = False

    def stop(self):
        self._stop = True
        self.wait(2000)

    def run(self):
        try:
            from winrt.windows.media.control import \
                GlobalSystemMediaTransportControlsSessionManager as Manager
        except ImportError:
            self.failed.emit("Following Spotify/YouTube needs the winrt packages (run setup.bat) "
                             "and Windows 10 or 11.")
            return
        try:
            from winrt.runtime import init_apartment, MTA
            init_apartment(MTA)              # this worker thread talks to Windows on its own
        except Exception:
            pass                             # already set up for this thread
        try:
            asyncio.run(self._loop(Manager))
        except Exception as e:
            self.failed.emit(f"Couldn't read what's playing: {e}")

    async def _loop(self, Manager):
        mgr = await Manager.request_async()
        while not self._stop:
            try:
                info = await self._read(mgr)
            except Exception:
                info = {}
            self.update.emit(info)
            await asyncio.sleep(self.interval)

    async def _read(self, mgr):
        sessions = list(mgr.get_sessions() or [])
        if not sessions:
            return {}
        current = mgr.get_current_session()

        def playing(s):
            try:
                return _enum(s.get_playback_info().playback_status) == PLAYING
            except Exception:
                return False

        live = [s for s in sessions if playing(s)]
        if live:
            # The current session if it's playing, otherwise Spotify, otherwise the first one
            cur_id = current.source_app_user_model_id if current else None
            live.sort(key=lambda s: (s.source_app_user_model_id != cur_id,
                                     "spotify" not in s.source_app_user_model_id.lower()))
            s = live[0]
        elif current:
            s = current
        else:
            return {}

        props = await s.try_get_media_properties_async()
        if props is None:
            return {}
        tl = s.get_timeline_properties()
        is_playing = playing(s)
        pos = _secs(tl.position)
        updated = _when(tl.last_updated_time)
        if is_playing and updated:
            pos += max(0.0, (datetime.now(timezone.utc) - updated).total_seconds())
        duration = _secs(tl.end_time) - _secs(tl.start_time)
        if duration > 0:
            pos = min(pos, duration)
        return {
            "app": app_label(s.source_app_user_model_id),
            "title": (props.title or "").strip(),
            "artist": (props.artist or "").strip(),
            "album": (props.album_title or "").strip(),
            "duration": duration if duration > 0 else None,
            "position": pos,
            "playing": is_playing,
            "at": time.monotonic(),
        }
