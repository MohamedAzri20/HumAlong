"""The parts of the main window that use live listening (see live.py):

- captions: no lyrics exist anywhere -> show what Whisper hears. In 🎧 Follow mode, a song that
  was heard from start to end is remembered, so next time its lyrics are there ahead of time.
- paste:    lyrics pasted by the user -> each line gets its time as it's heard, then saved.
- sync:     lyrics found but YouTube's timing is off (video intros) -> measure and fix the offset.
"""
import time

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QVBoxLayout

from align import SequentialAligner, best_offset, clean_pasted
from lookup import cache_load, cache_save
from lrc import Line, is_latin_only, to_lrc
from romanize import romanize_lines

SYNC_GIVE_UP = 45          # seconds of listening before auto-sync gives up
LEARN_START_MAX = 20       # a learned song must be heard from (about) the start...
LEARN_END_MARGIN = 25      # ...to (about) the end


class LiveModes:
    def _live_init(self):
        self.live = None            # running LiveListener
        self.live_kind = None       # "captions" | "paste" | "sync"
        self.live_req = None
        self.live_started = 0.0
        self.captions = []
        self.aligner = None
        self.learn = None           # what we need to remember a captioned song
        self.sync_heard = []
        self.context = "file"       # "file" | "spotify" | "browser" | "listen": timing differs per source
        self.np_duration = None
        self.live_why = ""
        self.sync_manual = False

    # ------------------------------------------------------------------ clock
    def raw_pos_at(self, mono):
        """Song position at a monotonic time (Follow / Listen modes)."""
        return self.np_base_pos + ((mono - self.np_base_at) if self.np_playing else 0.0)

    # ------------------------------------------------------------------ offsets per source
    @staticmethod
    def offset_for(cached, ctx):
        offs = (cached or {}).get("offsets") or {}
        if ctx in offs:
            return float(offs[ctx])
        return float((cached or {}).get("offset", 0) or 0) if ctx == "file" else 0.0

    def save_offset(self):
        if not self.key:
            return
        cached = cache_load(self.key) or {}
        offs = dict(cached.get("offsets") or {})
        offs[self.context] = self.offset
        cache_save(self.key, offsets=offs)

    # ------------------------------------------------------------------ start / stop
    def start_live(self, kind, source):
        self.stop_live()
        from live import LiveListener
        req = self.req
        self.live_kind, self.live_req = kind, req
        self.live_started = time.monotonic()
        emit = self.live_event.emit
        self.live = LiveListener(
            source,
            on_line=lambda text, s, e: emit(req, "line", (text, s, e)),
            on_status=lambda s: emit(req, "status", s),
            on_error=lambda s: emit(req, "error", s))
        self.live.start()
        self._update_buttons()

    def stop_live(self, save=True):
        if self.live is None:
            return
        self.live.stop()
        if save:
            try:
                self._live_finish()
            except Exception:
                pass
        self.live = None
        self.live_kind = None
        self.learn = None
        self._update_buttons()

    def _live_finish(self):
        """Remember what was heard, when it's complete enough to be useful next time."""
        if self.live_kind == "captions" and self.learn and len(self.captions) >= 6:
            ln = self.learn
            dur = ln.get("duration")
            if dur and ln["start_pos"] <= LEARN_START_MAX and ln.get("max_pos", 0) >= dur - LEARN_END_MARGIN:
                cache_save(ln["key"], lrc=to_lrc(self.captions, ln["title"], ln["artist"]),
                           source="heard while it played (Whisper) — may have mistakes",
                           title=ln["title"], artist=ln["artist"])
        elif self.live_kind == "paste" and self.aligner and self.learn:
            ln = self.learn
            if self.aligner.matched() >= 0.6:
                cache_save(ln["key"], lrc=to_lrc(self.aligner.lines(final=True), ln["title"], ln["artist"]),
                           source="your pasted lyrics, timed while it played",
                           title=ln["title"], artist=ln["artist"])

    def _source_for_live(self):
        return "pc" if self.mode == "follow" else self.settings["listen_source"]

    def _learn_info(self, raw_now):
        info = getattr(self, "cur_info", None)
        if not self.key or not info:
            return None
        return {"key": self.key, "title": info.get("title", ""), "artist": info.get("artist", ""),
                "start_pos": raw_now, "max_pos": raw_now, "duration": self.np_duration}

    # ------------------------------------------------------------------ the three modes
    def start_captions(self, why):
        self.captions = []
        self.lines, self.times, self.roman = [], [], None
        self.show_message("Listening… lines appear here as they're sung")
        self.live_why = why
        self.set_status(why)
        self.learn = self._learn_info(self.position() or 0.0) if self.mode == "follow" else None
        self.start_live("captions", self._source_for_live())

    def start_paste_live(self, texts):
        self.aligner = SequentialAligner(texts)
        self.learn = self._learn_info(self.position() or 0.0)
        self._show_live_lines(self.aligner.lines())
        self.lyrics_source = "Your pasted lyrics: timing them as the song plays…"
        self.live_why = self.lyrics_source
        self.set_status(self.lyrics_source)
        self.start_live("paste", self._source_for_live())

    def start_sync(self, manual=False):
        if not self.lines or self.mode not in ("follow", "listen"):
            return
        self.sync_heard = []
        self.sync_manual = manual
        self.set_status("Checking the timing against the song…")
        self.start_live("sync", self._source_for_live())

    # ------------------------------------------------------------------ results
    def on_live_event(self, req, kind, payload):
        if self.live is None or req != self.live_req:
            return
        if kind == "status":
            if self.live_kind == "sync":
                if self.sync_manual:
                    self.set_status(payload)
            else:
                self.set_status(f"{payload}  {self.live_why}")
            return
        if kind == "error":
            failed = self.live_kind
            self.stop_live(save=False)
            if failed == "captions" or (failed == "paste" and not self.lines):
                self.show_message("Couldn't listen to the song")
            self.set_status(payload)
            return
        text, start, _end = payload
        raw = self.raw_pos_at(start)
        if self.live_kind == "captions":
            self.captions.append(Line(raw - self.offset, text))
            self._show_live_lines(self.captions)
        elif self.live_kind == "paste":
            self.aligner.feed(text, raw - self.offset)
            self._show_live_lines(self.aligner.lines())
            done = sum(1 for t in self.aligner.times if t is not None)
            self.set_status(f"Your pasted lyrics: {done} of {len(self.aligner.texts)} lines timed so far. "
                            "Let the song play to the end once and HumAlong remembers it.")
        elif self.live_kind == "sync":
            self.sync_heard.append((text, raw))
            found = best_offset(self.sync_heard, self.lines) if len(self.sync_heard) >= 2 else None
            if found:
                new, _votes = found
                change = new - self.offset
                if abs(change) >= 0.3:
                    self.offset = round(new, 2)
                    self._show_offset()
                    self.cur_index = -2
                    self.save_offset()
                    self.set_status(f"Synced to the song: lyrics moved {change:+.1f}s.")
                else:
                    self.set_status(getattr(self, "lyrics_source", "") + "  ·  Timing checked ✓"
                                    if not self.sync_manual else "Timing is already right ✓")
                self.stop_live(save=False)
            elif time.monotonic() - self.live_started > SYNC_GIVE_UP:
                if self.sync_manual:
                    self.set_status("Couldn't match what's playing to these lyrics. "
                                    "Use ◀ Earlier / Later ▶, or 🔎 Search if they're the wrong song.")
                self.stop_live(save=False)

    def _show_live_lines(self, lines):
        self.lines = list(lines)
        self.times = [l.t for l in self.lines]
        latin = is_latin_only(self.lines)
        self.roman_btn.setEnabled(not latin)
        self.roman = romanize_lines([l.text for l in self.lines]) \
            if (self.roman_btn.isChecked() and not latin) else None
        self._fill_list()
        self.cur_index = -2

    def note_stream_position(self, raw):
        if self.learn is not None:
            self.learn["max_pos"] = max(self.learn.get("max_pos", 0), raw)


class PasteDialog(QDialog):
    def __init__(self, parent, where):
        super().__init__(parent)
        self.setWindowTitle("Paste lyrics")
        self.resize(460, 520)
        lay = QVBoxLayout(self)
        tip = QLabel("Paste the song's lyrics, one line per line. Labels like [Chorus] are skipped.\n" + where)
        tip.setWordWrap(True)
        lay.addWidget(tip)
        self.edit = QPlainTextEdit()
        lay.addWidget(self.edit, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def lines(self):
        return clean_pasted(self.edit.toPlainText())
