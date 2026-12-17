"""HumAlong: drop a song, or play one in Spotify / YouTube, and sing along.

Lyrics come from (in order): a .lrc file next to the song, HumAlong's own cache, LRCLIB,
and finally Whisper writing them out of the song itself (dropped files only).

Hotkeys (work from any app): Ctrl+Alt+L show/hide the floating bar,
Ctrl+Alt+[ lyrics earlier, Ctrl+Alt+] lyrics later.
"""
import json
import os
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QPoint, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontDatabase, QIcon, QKeySequence, QShortcut
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QHBoxLayout, QInputDialog, QLabel,
                               QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
                               QMenu, QPushButton, QSlider, QToolButton, QVBoxLayout, QWidget,
                               QAbstractItemView)
from PySide6.QtGui import QActionGroup

from floating_bar import FloatingBar
from lookup import (AUDIO_EXTS, cache_load, cache_save, clean_title, read_tags, search_lrclib,
                    sidecar_lrc, song_key)
from lrc import index_at, is_latin_only, parse_lrc, to_lrc
from romanize import romanize_lines
from live_modes import LiveModes, PasteDialog

from paths import APP_DIR, DATA, FROZEN, SETTINGS_FILE, VERSION
DEFAULTS = {"bar_visible": True, "bar_x": None, "bar_y": None, "bar_font": 16, "bar_width": 620,
            "roman": False, "volume": 80, "auto_transcribe": True, "geometry": None,
            "font": "Segoe UI", "lyrics_size": 12, "bar_colour": "auto", "bar_backdrop": False,
            "gpu_offer": "ask", "last_update_check": 0, "skip_version": "",
            "listen_source": "mic", "audd_key": "", "auto_sync": True,
            "visualizer": False, "bar_visualizer": True, "settings_version": 2}
# Fonts that come with Windows. Tamil/Hindi letters fall back to Nirmala UI automatically.
FONTS = ["Segoe UI", "Bahnschrift", "Calibri", "Georgia", "Verdana", "Trebuchet MS",
         "Nirmala UI", "Comic Sans MS", "Cascadia Code"]
OFFSET_STEP = 0.25

STYLE = """
QWidget { background: #14141b; color: #e8e8ee; font-family: 'Segoe UI'; font-size: 9.5pt; }
QComboBox { background: #23232e; border: 1px solid #33333f; border-radius: 8px; padding: 5px 10px; }
QPushButton { background: #23232e; border: 1px solid #33333f; border-radius: 8px; padding: 5px 10px; }
QPushButton:hover { background: #2d2d3a; }
QPushButton:checked { background: #4b3fb0; border-color: #6a5cf0; }
QPushButton:disabled { color: #666; }
QListWidget { border: none; background: #14141b; outline: 0; }
QListWidget::item { padding: 4px; border: none; }
QListWidget::item:selected { background: transparent; }
QSlider::groove:horizontal { height: 4px; background: #33333f; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #6a5cf0; border-radius: 2px; }
QSlider::handle:horizontal { background: #ffd54a; width: 12px; margin: -5px 0; border-radius: 6px; }
QLabel#source { color: #9a9ab0; }
QLabel#status { color: #9a9ab0; font-size: 9.5pt; }
"""


def load_settings():
    s = dict(DEFAULTS)
    try:
        saved = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        if saved.get("settings_version", 1) < 2:          # v1 text was too big: take the new sizes
            for k in ("bar_font", "bar_width", "geometry"):
                saved.pop(k, None)
            saved["settings_version"] = 2
        s.update(saved)
    except Exception:
        pass
    if s.get("gpu_offer") == "later":                     # "Not now" only lasts one session
        s["gpu_offer"] = "ask"
    return s


class HumAlong(LiveModes, QMainWindow):
    ui_event = Signal(int, str, object)       # (request id, kind, payload) from worker threads
    hk_bar = Signal()
    hk_earlier = Signal()
    hk_later = Signal()
    upd_event = Signal(str, object)           # update checker results (kind, payload)
    live_event = Signal(int, str, object)     # live listening (request id, kind, payload)

    def __init__(self):
        super().__init__()
        self.settings = load_settings()
        self.setWindowTitle(f"HumAlong {VERSION}")
        icon = APP_DIR / "icon.ico"
        if icon.exists():
            self.setWindowIcon(QIcon(str(icon)))
        self.setAcceptDrops(True)
        self.resize(620, 560)

        # state
        self.mode = "file"            # "file" or "follow"
        self.req = 0                  # bumps on every new song; stale worker results are ignored
        self.lines, self.times, self.roman = [], [], None
        self.key, self.offset, self.cur_index = None, 0.0, -2
        self.file_path, self.file_info = None, None
        self.track_key = None
        self.np_base_pos, self.np_base_at, self.np_playing = 0.0, time.monotonic(), False
        self.np_thread = None
        self.dragging_slider = False

        self._live_init()
        self.cur_info = None
        self._build_ui()
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.audio.setVolume(self.settings["volume"] / 100)
        self.player.setAudioOutput(self.audio)
        self.player.durationChanged.connect(lambda d: self.slider.setRange(0, max(0, d)))
        self.player.playbackStateChanged.connect(self._update_play_button)
        self.player.errorOccurred.connect(lambda _e, msg: self.set_status(f"Can't play this file: {msg}"))

        self.bar = FloatingBar(self.settings["bar_font"], self.settings["bar_width"], self.settings["font"],
                               self.settings["bar_colour"], self.settings["bar_backdrop"])
        self.bar.moved.connect(self._bar_moved)
        self.bar.hidden_by_user.connect(lambda: self._set_bar(False))
        self.bar.style_changed.connect(self._bar_style)
        self.bar.look_changed.connect(self._bar_look)
        self.bar.viz_wanted = self.settings["bar_visualizer"]
        self.bar.viz_toggled.connect(self._bar_viz)
        self.analyzer = None
        self.viz_timer = QTimer(self)
        self.viz_timer.timeout.connect(self._viz_tick)
        if self.settings["visualizer"]:
            self.viz_btn.setChecked(True)               # starts it
        if self.settings["bar_x"] is not None:
            self.bar.move(QPoint(self.settings["bar_x"], self.settings["bar_y"]))
        else:
            scr = QApplication.primaryScreen().availableGeometry()
            self.bar.move(scr.center().x() - self.bar.width() // 2, scr.bottom() - 190)
        self._set_bar(self.settings["bar_visible"])

        self.ui_event.connect(self.on_event)
        self.upd_event.connect(self.on_update_event)
        self.live_event.connect(self.on_live_event)
        self.update_info = None
        if FROZEN and time.time() - float(self.settings.get("last_update_check") or 0) > 20 * 3600:
            QTimer.singleShot(5000, lambda: self.check_updates(quiet=True))
        self.hk_bar.connect(lambda: self._set_bar(not self.bar.isVisible()))
        self.hk_earlier.connect(lambda: self.nudge(-OFFSET_STEP))
        self.hk_later.connect(lambda: self.nudge(OFFSET_STEP))
        self._start_hotkeys()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(50)
        self.show_message("Drop a song here  ·  or press  🎧 Follow  for Spotify / YouTube")
        geo = self.settings.get("geometry")
        if geo:
            try:
                self.restoreGeometry(bytes.fromhex(geo))
            except Exception:
                pass

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        root = QWidget()
        v = QVBoxLayout(root)
        v.setContentsMargins(14, 12, 14, 10)
        v.setSpacing(8)

        top = QHBoxLayout()
        self.open_btn = QPushButton("📂  Open song")
        self.open_btn.clicked.connect(self.pick_file)
        self.follow_btn = QPushButton("🎧  Follow")
        self.follow_btn.setToolTip("Sing along with whatever Spotify or YouTube is playing")
        self.follow_btn.setCheckable(True)
        self.follow_btn.toggled.connect(self.set_follow)
        self.listen_btn = QToolButton()
        self.listen_btn.setText("🎤  Listen")
        self.listen_btn.setToolTip("Record 10 seconds, find the song and show its lyrics in time.\n"
                                   "Use the arrow to choose the microphone or the PC's own sound.")
        self.listen_btn.setPopupMode(QToolButton.MenuButtonPopup)
        self.listen_btn.clicked.connect(self.start_listen)
        lmenu = QMenu(self)
        group = QActionGroup(lmenu)
        for key, label in (("mic", "From the microphone (music around you)"),
                           ("pc", "From this PC's sound")):
            act = lmenu.addAction(label)
            act.setCheckable(True)
            act.setChecked(self.settings["listen_source"] == key)
            act.triggered.connect(lambda _=False, k=key: self._set_listen_source(k))
            group.addAction(act)
        lmenu.addSeparator()
        lmenu.addAction("AudD key…", self.ask_audd_key)
        self.listen_btn.setMenu(lmenu)
        self.listen_btn.setStyleSheet(
            "QToolButton { background: #23232e; border: 1px solid #33333f; border-radius: 8px;"
            " padding: 5px 18px 5px 10px; } QToolButton:hover { background: #2d2d3a; }")
        self.bar_btn = QPushButton("🪟  Bar")
        self.bar_btn.setToolTip("Show or hide the floating lyrics bar (Ctrl+Alt+L)")
        self.bar_btn.setCheckable(True)
        self.bar_btn.toggled.connect(self._set_bar)
        self.font_box = QComboBox()
        self.font_box.setToolTip("Lyrics font")
        installed = set(QFontDatabase.families())
        fonts = [f for f in FONTS if f in installed] or ["Segoe UI"]
        self.font_box.addItems(fonts)
        if self.settings["font"] in fonts:
            self.font_box.setCurrentText(self.settings["font"])
        for i, f in enumerate(fonts):
            self.font_box.setItemData(i, QFont(f, 10), Qt.FontRole)     # each name in its own font
        self.font_box.currentTextChanged.connect(self.set_font)
        smaller = QPushButton("A−")
        smaller.setToolTip("Smaller lyrics")
        smaller.clicked.connect(lambda: self.set_size(-1))
        bigger = QPushButton("A+")
        bigger.setToolTip("Bigger lyrics")
        bigger.clicked.connect(lambda: self.set_size(1))
        top.addWidget(self.open_btn)
        top.addWidget(self.follow_btn)
        top.addWidget(self.listen_btn)
        top.addStretch(1)
        top.addWidget(self.font_box)
        top.addWidget(smaller)
        top.addWidget(bigger)
        top.addWidget(self.bar_btn)
        self.viz_btn = QPushButton("〰")
        self.viz_btn.setCheckable(True)
        self.viz_btn.setToolTip("Music visualizer: bars that move with the music\n"
                                "(also under the words in the floating bar; right-click the bar to change)")
        self.viz_btn.toggled.connect(self.set_visualizer)
        top.addWidget(self.viz_btn)
        self.update_btn = QPushButton("⬆  Update")
        self.update_btn.setStyleSheet("background: #4b3fb0; border-color: #6a5cf0;")
        self.update_btn.clicked.connect(self.start_update)
        self.update_btn.hide()
        top.addWidget(self.update_btn)
        self.info_btn = QPushButton("ⓘ")
        self.info_btn.setToolTip("Updates and about")
        info_menu = QMenu(self)
        info_menu.addAction("Check for updates", lambda: self.check_updates(quiet=False))
        info_menu.addAction("What's new on GitHub",
                            lambda: QDesktopServices.openUrl(QUrl("https://github.com/MohamedAzri20/HumAlong/releases")))
        info_menu.addSeparator()
        info_menu.addAction(f"About HumAlong {VERSION}", self.show_about)
        self.info_btn.setMenu(info_menu)
        top.addWidget(self.info_btn)
        v.addLayout(top)

        self.source = QLabel("")
        self.source.setObjectName("source")
        v.addWidget(self.source)
        from visualizer import VisualizerWidget
        self.viz = VisualizerWidget()
        self.viz.hide()
        v.addWidget(self.viz)

        self.list = QListWidget()
        self.list.setWordWrap(True)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.setFocusPolicy(Qt.NoFocus)
        self.list.itemClicked.connect(self.line_clicked)
        v.addWidget(self.list, 1)

        play = QHBoxLayout()
        self.play_btn = QPushButton("▶")
        self.play_btn.setFixedWidth(46)
        self.play_btn.clicked.connect(self.toggle_play)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.sliderPressed.connect(lambda: setattr(self, "dragging_slider", True))
        self.slider.sliderReleased.connect(self._slider_released)
        self.time_lbl = QLabel("0:00 / 0:00")
        play.addWidget(self.play_btn)
        play.addWidget(self.slider, 1)
        play.addWidget(self.time_lbl)
        self.play_row = QWidget()
        self.play_row.setLayout(play)
        play.setContentsMargins(0, 0, 0, 0)
        v.addWidget(self.play_row)

        tools = QHBoxLayout()
        self.roman_btn = QPushButton("Aa  English letters")
        self.roman_btn.setCheckable(True)
        self.roman_btn.setChecked(self.settings["roman"])
        self.roman_btn.toggled.connect(self.set_roman)
        earlier = QPushButton("◀ Earlier")
        earlier.setToolTip("Lyrics show up too late? Move them earlier (Ctrl+Alt+[)")
        earlier.clicked.connect(lambda: self.nudge(-OFFSET_STEP))
        self.offset_lbl = QLabel("Timing 0.00s")
        later = QPushButton("Later ▶")
        later.setToolTip("Lyrics show up too early? Move them later (Ctrl+Alt+])")
        later.clicked.connect(lambda: self.nudge(OFFSET_STEP))
        self.sync_btn = QPushButton("🎯  Sync")
        self.sync_btn.setToolTip("Listen to the song for a moment and line the lyrics up with it\n"
                                 "(for Spotify / YouTube / 🎤 Listen)")
        self.sync_btn.clicked.connect(lambda: self.start_sync(manual=True))
        self.paste_btn = QPushButton("📋  Paste")
        self.paste_btn.setToolTip("Paste this song's lyrics (new or AI-made songs) and HumAlong times them")
        self.paste_btn.clicked.connect(self.paste_lyrics)
        self.search_btn = QPushButton("🔎  Search")
        self.search_btn.setToolTip("Wrong lyrics? Search LRCLIB with your own spelling of the song")
        self.search_btn.clicked.connect(self.manual_search)
        self.whisper_btn = QPushButton("✍  Whisper")
        self.whisper_btn.setToolTip("Let Whisper write the lyrics by listening to this file")
        self.whisper_btn.clicked.connect(self.force_whisper)
        self.edit_btn = QPushButton("📝  Edit")
        self.edit_btn.setToolTip("Save the lyrics as a .lrc file next to the song and open it in Notepad.\n"
                                 "HumAlong always uses that file first, so your fixes stick.")
        self.edit_btn.clicked.connect(self.edit_lyrics)
        for w in (self.roman_btn, earlier, self.offset_lbl, later, self.sync_btn):
            tools.addWidget(w)
        tools.addStretch(1)
        for w in (self.paste_btn, self.search_btn, self.whisper_btn, self.edit_btn):
            tools.addWidget(w)
        v.addLayout(tools)

        self.status = QLabel("")
        self.status.setObjectName("status")
        self.status.setWordWrap(True)
        v.addWidget(self.status)
        self.setCentralWidget(root)

        for b in root.findChildren(QPushButton):
            b.setFocusPolicy(Qt.NoFocus)               # so Space always means play/pause
        QShortcut(QKeySequence(Qt.Key_Space), self, activated=self.toggle_play)
        QShortcut(QKeySequence("Ctrl+O"), self, activated=self.pick_file)
        self._update_buttons()

    def _update_buttons(self):
        file_mode = self.mode == "file"
        self.play_row.setVisible(file_mode)
        self.whisper_btn.setEnabled(file_mode and self.file_path is not None)
        self.edit_btn.setEnabled(file_mode and self.file_path is not None)
        self.search_btn.setEnabled(self.key is not None)
        live_kind = getattr(self, "live_kind", None)
        self.sync_btn.setEnabled(self.mode in ("follow", "listen") and bool(self.lines)
                                 and live_kind not in ("captions", "paste"))
        self.paste_btn.setEnabled((self.mode == "file" and self.file_path is not None)
                                  or (self.mode in ("follow", "listen") and (self.key is not None
                                                                              or live_kind in ("captions", "paste"))))

    def set_status(self, text):
        self.status.setText(text)

    # ------------------------------------------------------------------ lyrics display
    def show_message(self, text):
        self.lines, self.times, self.roman, self.cur_index = [], [], None, -2
        self.list.clear()
        it = QListWidgetItem(text)
        it.setTextAlignment(Qt.AlignCenter)
        it.setForeground(QColor("#8a8aa0"))
        self.list.addItem(it)
        self.bar.set_lines("", text if len(text) < 60 else "♪", "")

    def set_lyrics(self, lines, source, key, offset):
        self.lines = lines
        self.times = [l.t for l in lines]
        self.roman = None
        self.key = key
        self.offset = float(offset or 0)
        self._show_offset()
        self.cur_index = -2
        latin = is_latin_only(lines)
        self.roman_btn.setEnabled(not latin)
        self.roman_btn.setToolTip("These lyrics are already in English letters" if latin else "")
        self.lyrics_source = f"Lyrics: {source}"
        self.set_status(self.lyrics_source)
        self._fill_list()
        if self.roman_btn.isChecked() and not latin:
            self._make_roman()
        self._update_buttons()

    def _texts(self):
        if self.roman_btn.isChecked() and self.roman is not None:
            return self.roman
        return [l.text for l in self.lines]

    def _fill_list(self):
        self.list.clear()
        font = self._font()
        for t in self._texts():
            it = QListWidgetItem(t or "♪")
            it.setTextAlignment(Qt.AlignCenter)
            it.setFont(font)
            it.setForeground(QColor("#8d8da3"))
            self.list.addItem(it)
        self.cur_index = -2

    def _font(self, current=False):
        f = QFont(self.settings["font"], self.settings["lyrics_size"] + (4 if current else 0))
        f.setBold(current)
        return f

    def set_font(self, family):
        self.settings["font"] = family
        self._save_settings()
        self.bar.set_family(family)
        self._restyle_list()

    def set_size(self, step):
        self.settings["lyrics_size"] = max(9, min(28, self.settings["lyrics_size"] + step))
        self._save_settings()
        self._restyle_list()

    def _restyle_list(self):
        if self.lines:
            self._fill_list()          # tick() re-highlights the current line

    def _make_roman(self):
        req, key, texts = self.req, self.key, [l.text for l in self.lines]
        self.set_status("Converting to English letters…")
        self._bg(req, lambda: self.ui_event.emit(req, "roman", (key, romanize_lines(texts))))

    def set_roman(self, on):
        self.settings["roman"] = on
        self._save_settings()
        if not self.lines:
            return
        if on and self.roman is None and not is_latin_only(self.lines):
            self._make_roman()
        else:
            self._fill_list()

    def _render(self, i):
        texts = self._texts()
        if 0 <= self.cur_index < self.list.count():
            old = self.list.item(self.cur_index)
            old.setFont(self._font())
            old.setForeground(QColor("#8d8da3"))
        self.cur_index = i
        if 0 <= i < self.list.count():
            it = self.list.item(i)
            f = self._font(current=True)
            it.setFont(f)
            it.setForeground(QColor("#ffd54a"))
            self.list.scrollToItem(it, QAbstractItemView.PositionAtCenter)
        elif self.list.count():
            self.list.scrollToItem(self.list.item(0), QAbstractItemView.PositionAtTop)

        def t(k):
            return (texts[k] or "♪") if 0 <= k < len(texts) else ""
        self.bar.set_lines(t(i - 1), t(i) if i >= 0 else "♪", t(i + 1))

    # ------------------------------------------------------------------ the clock
    def position(self):
        if self.mode == "file":
            return self.player.position() / 1000.0 if self.file_path else None
        if self.np_playing:
            return self.np_base_pos + (time.monotonic() - self.np_base_at)
        return self.np_base_pos

    def tick(self):
        pos = self.position()
        if pos is None:
            return
        if self.mode == "file":
            if not self.dragging_slider:
                self.slider.setValue(int(pos * 1000))
            dur = self.player.duration() / 1000.0
            self.time_lbl.setText(f"{_mmss(pos)} / {_mmss(dur)}")
        if not self.lines:
            return
        i = index_at(self.times, pos - self.offset)
        if i != self.cur_index:
            self._render(i)

    # ------------------------------------------------------------------ timing offset
    def nudge(self, step):
        if not self.lines:
            return
        self.offset = round(self.offset + step, 2)
        self._show_offset()
        self.cur_index = -2
        self.save_offset()

    def _show_offset(self):
        self.offset_lbl.setText(f"Timing {self.offset:+.2f}s")

    # ------------------------------------------------------------------ files
    def pick_file(self):
        exts = " ".join(f"*{e}" for e in sorted(AUDIO_EXTS))
        start = str(Path.home() / "Music")
        path, _ = QFileDialog.getOpenFileName(self, "Open a song", start, f"Songs ({exts});;All files (*)")
        if path:
            self.load_file(path)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            for u in e.mimeData().urls():
                if Path(u.toLocalFile()).suffix.lower() in AUDIO_EXTS:
                    e.acceptProposedAction()
                    return

    def dropEvent(self, e):
        for u in e.mimeData().urls():
            p = u.toLocalFile()
            if Path(p).suffix.lower() in AUDIO_EXTS:
                self.load_file(p)
                return

    def load_file(self, path, autoplay=True):
        self.stop_live()
        self.mode = "file" if self.mode == "listen" else self.mode
        if self.mode == "follow":
            self.file_path = None                      # so leaving follow mode doesn't reload the old file
            self.follow_btn.setChecked(False)          # also calls set_follow(False)
        self.req += 1
        req = self.req
        self.file_path = path
        info = read_tags(path)
        if not info["title"]:
            info["title"] = Path(path).stem
        info["key"] = song_key(info["title"], info["artist"])
        info["ctx"] = "file"
        self.context = "file"
        self.file_info = info
        self.cur_info = info
        self.key = info["key"]
        name = f"{info['title']}" + (f"  —  {info['artist']}" if info["artist"] else "")
        self.source.setText(f"📄  {name}")
        self.setWindowTitle(f"HumAlong · {info['title']}")
        self.show_message("Looking for lyrics…")
        self.set_status("")
        self.player.setSource(QUrl.fromLocalFile(path))
        if autoplay:
            self.player.play()
        self._update_buttons()
        self._bg(req, self._find, req, info, path, info["duration"])

    def toggle_play(self):
        if self.mode != "file" or not self.file_path:
            return
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    def _update_play_button(self, state):
        self.play_btn.setText("⏸" if state == QMediaPlayer.PlayingState else "▶")

    def _slider_released(self):
        self.dragging_slider = False
        self.player.setPosition(self.slider.value())

    def line_clicked(self, item):
        row = self.list.row(item)
        if self.mode == "file" and self.file_path and 0 <= row < len(self.lines):
            self.player.setPosition(int(max(0.0, self.lines[row].t + self.offset) * 1000))

    def force_whisper(self):
        if not self.file_path:
            return
        self.stop_live()
        self.req += 1
        self.show_message("Getting Whisper ready…")
        self._bg(self.req, self._find, self.req, self.file_info, self.file_path,
                 self.file_info["duration"], True)

    def edit_lyrics(self):
        if not self.file_path or not self.lines:
            QMessageBox.information(self, "HumAlong", "There are no lyrics to edit yet.")
            return
        lrc_path = Path(self.file_path).with_suffix(".lrc")
        if not lrc_path.exists():
            lrc_path.write_text(to_lrc(self.lines, self.file_info["title"], self.file_info["artist"]),
                                encoding="utf-8")
        try:
            os.startfile(str(lrc_path))            # Notepad (or whatever opens .lrc)
        except Exception:
            pass
        self.set_status(f"Editing {lrc_path.name}. Save it, then drop the song again to reload.")

    # ------------------------------------------------------------------ follow Spotify / YouTube
    # ------------------------------------------------------------------ 🎤 listen and identify
    def _set_listen_source(self, key):
        self.settings["listen_source"] = key
        self._save_settings()

    def ask_audd_key(self):
        box = QInputDialog(self)
        box.setWindowTitle("AudD key")
        box.setLabelText("🎤 Listen uses AudD to recognise songs (like Shazam).\n"
                         "Get a free key at dashboard.audd.io (300 free songs, no card),\n"
                         "then paste it here. It stays on this PC only.")
        box.setTextValue(self.settings.get("audd_key", ""))
        box.resize(460, 160)
        if box.exec():
            self.settings["audd_key"] = box.textValue().strip()
            self._save_settings()
            return bool(self.settings["audd_key"])
        return False

    def start_listen(self):
        self.stop_live()
        if self.follow_btn.isChecked():
            self.follow_btn.blockSignals(True)
            self.follow_btn.setChecked(False)
            self.follow_btn.blockSignals(False)
        self.player.pause()
        self.mode = "listen"
        self.context = "listen"
        self.req += 1
        req = self.req
        self.key = None
        self.cur_info = None
        self.offset = 0.0
        self._show_offset()
        self.np_playing = False
        source = self.settings["listen_source"]
        where = "the microphone" if source == "mic" else "this PC's sound"
        if not self.settings.get("audd_key"):
            # No key: we can't name the song, but we can show the words as they're sung
            self.source.setText(f"🎤  Live captions from {where}")
            self.setWindowTitle("HumAlong · Live captions")
            self._start_clock_now()
            self.start_captions("Showing the words a moment after they're sung. To name songs and sing "
                                "ahead, add a free AudD key: 🎤 ▾ → AudD key…")
            self._update_buttons()
            return
        self.source.setText(f"🎤  Listening to {where}…")
        self.setWindowTitle("HumAlong · Listening")
        self.show_message("Listening… keep the music playing")
        self.set_status("")
        self.listen_btn.setEnabled(False)
        self._update_buttons()
        token = self.settings["audd_key"]

        def run():
            emit = lambda kind, payload: self.ui_event.emit(req, kind, payload)
            try:
                import listen
                pcm, t0, _peak = listen.record(
                    source, progress=lambda left: emit("status", f"Listening… {left}s"),
                    cancelled=lambda: req != self.req)
                emit("status", "Finding the song…")
                found = listen.identify(listen.to_wav(pcm), token)
                emit("heard", (found, t0))
            except listen.ListenError as e:
                emit("listen_failed", str(e))
            except ImportError as e:
                emit("listen_failed", f"🎤 Listen needs an extra package: {e.name}. Run setup.bat again.")
            except Exception as e:
                emit("listen_failed", f"Listening failed: {e}")
        threading.Thread(target=run, daemon=True).start()

    def _start_clock_now(self):
        self.np_base_pos, self.np_base_at, self.np_playing = 0.0, time.monotonic(), True

    def _on_heard(self, req, found, t0):
        self.listen_btn.setEnabled(True)
        if not found:
            # Probably new, unreleased or AI-made: show live captions instead
            self.source.setText("🎤  Not recognised · live captions")
            self._start_clock_now()
            self.start_captions("AudD didn't know this song (new or AI-made?). Showing the words as "
                                "they're sung. 📋 Paste lyrics to sing ahead.")
            return
        title, artist = found["title"], found["artist"]
        # Where the song is now = where the clip started in the song + time since the clip started
        self.np_base_pos = found["position"] + (time.monotonic() - t0)
        self.np_base_at = time.monotonic()
        self.np_playing = True
        info = {"title": title, "artist": artist, "album": found["album"],
                "key": song_key(title, artist), "ctx": "listen"}
        self.key = info["key"]
        self.cur_info = info
        self.source.setText(f"🎤  Heard: {title}" + (f"  —  {artist}" if artist else "")
                            + "   (press 🎤 Listen again to re-sync)")
        self.setWindowTitle(f"HumAlong · {title}")
        self.show_message("Found it, getting the lyrics…")
        self._update_buttons()
        self._bg(req, self._find, req, info, None, None)

    def set_follow(self, on):
        self.stop_live()
        if on:
            self.mode = "follow"
            self.player.pause()
            self.req += 1
            self.track_key = None
            self.key = None
            self.source.setText("🎧  Waiting for Spotify or YouTube to play something…")
            self.setWindowTitle("HumAlong · Following")
            self.show_message("Play a song in Spotify or YouTube")
            if self.np_thread is None:
                from nowplaying import NowPlaying
                self.np_thread = NowPlaying()
                self.np_thread.update.connect(self.on_now_playing)
                self.np_thread.failed.connect(self._follow_failed)
                self.np_thread.start()
        else:
            self.mode = "file"
            self.req += 1
            self.source.setText("")
            self.setWindowTitle("HumAlong")
            if self.file_path:
                self.load_file(self.file_path, autoplay=False)
            else:
                self.key = None
                self.show_message("Drop a song here  ·  or press  🎧 Follow  for Spotify / YouTube")
        self._update_buttons()

    def _follow_failed(self, msg):
        self.set_status(msg)
        self.np_thread = None
        self.follow_btn.setChecked(False)

    def on_now_playing(self, d):
        if self.mode != "follow":
            return
        if not d or not d.get("title"):
            self.np_playing = False
            return
        key = (d["app"], d["title"], d["artist"])
        if key != self.track_key:
            self.track_key = key
            self._new_stream_track(d)
        # Keep our own smooth clock; only jump when Windows' position really disagrees (seek/pause)
        reported = d["position"] + (time.monotonic() - d["at"])
        if d.get("duration"):
            self.np_duration = d["duration"]
        self.note_stream_position(reported)
        if d["playing"] != self.np_playing or abs(self.position() - reported) > 0.6:
            self.np_base_pos, self.np_base_at = reported, time.monotonic()
        self.np_playing = d["playing"]

    def _new_stream_track(self, d):
        self.stop_live()                         # remembers the previous song if it was heard fully
        self.req += 1
        req = self.req
        spotify = d["app"] == "Spotify"
        self.context = "spotify" if spotify else "browser"
        self.np_duration = d.get("duration")
        title, artist = clean_title(d["title"], d["artist"], split=not spotify)
        # Spotify's length is exact; a YouTube video's includes intros, so it only helps rank results
        info = {"title": title, "artist": artist, "album": d.get("album", ""),
                "key": song_key(title, artist), "ctx": self.context, "strict": spotify}
        self.key = info["key"]
        self.cur_info = info
        self.source.setText(f"🎧  {d['app']}  ·  {title}" + (f"  —  {artist}" if artist else ""))
        self.setWindowTitle(f"HumAlong · {title}")
        self.show_message("Looking for lyrics…")
        self.set_status("")
        self.np_base_pos, self.np_base_at = d["position"], d["at"]
        self._bg(req, self._find, req, info, None, d.get("duration"))
        self._update_buttons()

    # ------------------------------------------------------------------ finding lyrics (worker thread)
    def _bg(self, req, fn, *args):
        def run():
            try:
                fn(*args)
            except Exception as e:
                self.ui_event.emit(req, "error", str(e))
        threading.Thread(target=run, daemon=True).start()

    def _find(self, req, info, path, duration, force_whisper=False, manual=None):
        def emit(kind, payload):
            self.ui_event.emit(req, kind, payload)

        key = info["key"]
        cached = cache_load(key) or {}
        offset = self.offset_for(cached, info.get("ctx", "file"))

        def found(lines, source):
            emit("lyrics", {"lines": lines, "source": source, "key": key, "offset": offset})

        if not force_whisper and not manual:
            if path:
                side = sidecar_lrc(path)
                lines = parse_lrc(side) if side else []
                if lines:
                    return found(lines, f"your file {Path(path).with_suffix('.lrc').name}")
            if cached.get("lrc"):
                lines = parse_lrc(cached["lrc"])
                if lines:
                    return found(lines, cached.get("source", "saved"))
            if cached.get("plain"):                       # lyrics pasted earlier, not timed yet
                texts = cached["plain"].splitlines()
                if path:
                    return self._align_file(req, info, path, texts, emit)
                return emit("plain", texts)

        if not force_whisper:
            q_title, q_artist = manual or (info["title"], info["artist"])
            emit("status", f"Searching LRCLIB for “{q_title}”…")
            hit, net_error = None, None
            try:
                hit = search_lrclib(q_title, q_artist, info.get("album", ""), None if manual else duration,
                                    strict_duration=info.get("strict", True))
            except Exception as e:
                net_error = e
            if hit:
                lines = parse_lrc(hit[0])
                if lines:
                    source = f"LRCLIB · {hit[1]}"
                    cache_save(key, lrc=hit[0], source=source, title=info["title"], artist=info["artist"])
                    return found(lines, source)
            what = f"“{q_title}”" + (f" by {q_artist}" if q_artist else "")
            reason = "Couldn't reach LRCLIB (offline?)." if net_error else f"No synced lyrics found for {what}."
            if manual:
                return emit("status", reason + " Try another spelling.")
            if not path:
                return emit("nolyrics", reason)
            if not self.settings["auto_transcribe"]:
                return emit("nolyrics", reason + " Press “✍ Whisper” to let Whisper write them.")
            emit("status", reason + " Letting Whisper write them from the song…")

        self._maybe_get_gpu_pack(req, emit)
        try:
            import transcriber
        except ImportError:
            return emit("nolyrics", "Whisper isn't installed. Run setup.bat again.")
        lines, lang = transcriber.transcribe(
            path,
            progress=lambda f: emit("status", f"Writing the lyrics from the song… {int(f * 100)}%"),
            status=lambda s: emit("status", s),
            cancelled=lambda: req != self.req)
        if not lines:
            return emit("nolyrics", "Whisper couldn't hear any singing in this file.")
        source = f"written by Whisper from the song (language: {lang}) — may have mistakes"
        cache_save(key, lrc=to_lrc(lines, info["title"], info["artist"]), source=source,
                   title=info["title"], artist=info["artist"])
        found(lines, source)

    def _align_file(self, req, info, path, texts, emit):
        """Pasted lyrics + a song file: Whisper listens to the file, each line gets its time."""
        from align import SequentialAligner
        self._maybe_get_gpu_pack(req, emit)
        import transcriber
        heard, _lang = transcriber.transcribe(
            path, progress=lambda f: emit("status", f"Timing your lyrics against the song… {int(f * 100)}%"),
            status=lambda s: emit("status", s), cancelled=lambda: req != self.req)
        aligner = SequentialAligner(texts)
        for h in heard:
            if h.text:
                aligner.feed(h.text, h.t)
        lines = aligner.lines(final=True)
        pct = int(aligner.matched() * 100)
        source = f"your pasted lyrics, timed by Whisper ({pct}% of lines matched)"
        cache_save(info["key"], lrc=to_lrc(lines, info["title"], info["artist"]), source=source,
                   title=info["title"], artist=info["artist"], plain=None)
        emit("lyrics", {"lines": lines, "source": source, "key": info["key"],
                        "offset": self.offset_for(cache_load(info["key"]), info.get("ctx", "file"))})

    def paste_lyrics(self):
        if self.mode == "file" and self.file_path:
            where = "Whisper will listen to the song file and time every line (takes a little while)."
        else:
            where = "Play the song: each line gets its time as it's sung, and HumAlong remembers it."
        dlg = PasteDialog(self, where)
        if not dlg.exec():
            return
        texts = dlg.lines()
        if not texts:
            return
        self.stop_live(save=False)
        if self.key:
            cache_save(self.key, plain="\n".join(texts))
        if self.mode == "file" and self.file_path:
            self.req += 1
            self.show_message("Timing your lyrics…")
            self._bg(self.req, self._align_file, self.req, self.file_info, self.file_path, texts,
                     lambda kind, payload, r=self.req: self.ui_event.emit(r, kind, payload))
        else:
            self.start_paste_live(texts)

    def _maybe_get_gpu_pack(self, req, emit):
        """Installed app on a PC with an NVIDIA card: offer the GPU pack once, before Whisper's
        first run. Runs on the worker thread and waits for the user's answer."""
        if not FROZEN or self.settings.get("gpu_offer") != "ask":
            return
        import gpu_pack
        if gpu_pack.installed() or not gpu_pack.has_nvidia_driver():
            return
        answer = {"choice": "later", "done": threading.Event()}
        emit("gpu_offer", answer)
        answer["done"].wait()
        if answer["choice"] != "download":
            return
        emit("status", "Downloading the GPU pack…")
        try:
            gpu_pack.download(
                progress=lambda d, t: emit("status", f"Downloading the GPU pack… {d * 100 // t}%  "
                                                     f"({d // 1_000_000} of {t // 1_000_000} MB)"),
                cancelled=lambda: req != self.req)
            emit("status", "GPU pack ready. Starting Whisper on the GPU…")
        except Exception as e:
            if str(e) == "cancelled":
                raise
            emit("status", f"GPU pack download failed ({e}). Using the CPU this time.")

    def manual_search(self):
        if not self.key:
            return
        self.stop_live()
        guess = ""
        if self.mode == "file" and self.file_info:
            guess = " - ".join(x for x in (self.file_info["artist"], self.file_info["title"]) if x)
        elif self.track_key:
            t, a = clean_title(self.track_key[1], self.track_key[2])
            guess = " - ".join(x for x in (a, t) if x)
        text, ok = QInputDialog.getText(self, "Search lyrics",
                                        "Artist - Song   (or just the song name)", text=guess)
        if not ok or not text.strip():
            return
        if " - " in text:
            artist, title = (x.strip() for x in text.split(" - ", 1))
        else:
            artist, title = "", text.strip()
        info = {"title": title, "artist": artist, "key": self.key, "ctx": self.context}
        self.req += 1
        path = self.file_path if self.mode == "file" else None
        self._bg(self.req, self._find, self.req, info, path, None, False, (title, artist))

    # ------------------------------------------------------------------ worker results
    def on_event(self, req, kind, payload):
        if kind == "gpu_offer":
            self._ask_gpu(payload, stale=req != self.req)
            return
        if kind in ("heard", "listen_failed") and req != self.req:
            self.listen_btn.setEnabled(True)          # a listen that was interrupted
            return
        if req != self.req:
            return                                    # an older song's result: ignore
        if kind == "status":
            self.set_status(payload)
        elif kind == "error":
            if payload != "cancelled":
                self.set_status(f"Something went wrong: {payload}")
        elif kind == "lyrics":
            self.set_lyrics(**payload)
            if (self.mode == "follow" and self.context == "browser" and self.settings.get("auto_sync")
                    and not (cache_load(self.key) or {}).get("offsets", {}).get("browser")):
                # YouTube videos often have intros: check the timing against what's playing
                QTimer.singleShot(1500, lambda r=req: r == self.req and self.mode == "follow"
                                  and self.live is None and self.start_sync())
        elif kind == "plain":
            self.start_paste_live(payload)
        elif kind == "nolyrics":
            if self.mode in ("follow", "listen"):
                self.start_captions(payload + " Showing the words as they're sung instead. "
                                    "📋 Paste the lyrics to sing ahead.")
            else:
                self.show_message("No lyrics for this one")
                self.set_status(payload)
        elif kind == "heard":
            self._on_heard(req, *payload)
        elif kind == "listen_failed":
            self.listen_btn.setEnabled(True)
            if payload != "cancelled":
                self.show_message("Couldn't listen")
                self.set_status(payload)
                self.source.setText("🎤  Listen")
        elif kind == "roman":
            key, lines = payload
            if key == self.key:
                self.roman = lines
                self.set_status(getattr(self, "lyrics_source", ""))
                if self.roman_btn.isChecked():
                    self._fill_list()

    def _ask_gpu(self, answer, stale):
        choice = "later"
        if not stale:
            box = QMessageBox(self)
            box.setWindowTitle("HumAlong")
            box.setIcon(QMessageBox.Question)
            box.setText("Use your NVIDIA graphics card to write lyrics?")
            box.setInformativeText(
                "Whisper is about to write this song's lyrics. On your NVIDIA card it's many times "
                "faster than on the CPU, but it needs NVIDIA's free GPU pack (about 1.3 GB, "
                "downloaded once).\n\nYou can keep using the CPU, it's just slower.")
            dl = box.addButton("Download GPU pack", QMessageBox.AcceptRole)
            later = box.addButton("Not now", QMessageBox.RejectRole)
            never = box.addButton("Don't ask again", QMessageBox.DestructiveRole)
            box.setDefaultButton(dl)
            box.exec()
            clicked = box.clickedButton()
            if clicked is dl:
                choice = "download"
            elif clicked is never:
                self.settings["gpu_offer"] = "never"
                self._save_settings()
            else:
                self.settings["gpu_offer"] = "later"        # don't ask again this session
        answer["choice"] = choice
        answer["done"].set()

    # ------------------------------------------------------------------ floating bar, hotkeys, settings
    def _set_bar(self, on):
        on = bool(on)
        self.bar.setVisible(on)
        if self.bar_btn.isChecked() != on:
            self.bar_btn.setChecked(on)
        self.settings["bar_visible"] = on
        self._save_settings()
        if on:
            self.cur_index = -2                       # repaint the bar on the next tick

    def _bar_moved(self, p):
        self.settings["bar_x"], self.settings["bar_y"] = p.x(), p.y()
        self._save_settings()

    def _bar_style(self, font, width):
        self.settings["bar_font"], self.settings["bar_width"] = font, width
        self._save_settings()

    # ------------------------------------------------------------------ visualizer
    def _viz_source(self):
        return "mic" if self.mode == "listen" and self.settings["listen_source"] == "mic" else "pc"

    def set_visualizer(self, on):
        self.settings["visualizer"] = bool(on)
        self._save_settings()
        if on:
            self.viz.show()
            self.bar.set_viz(self.settings["bar_visualizer"])
            self.viz_timer.start(33)
        else:
            self.viz_timer.stop()
            if self.analyzer:
                self.analyzer.stop()
                self.analyzer = None
            self.viz.hide()
            self.bar.set_viz(False)

    def _viz_tick(self):
        want = self._viz_source()
        if self.analyzer is None or self.analyzer.source != want:
            if self.analyzer:
                self.analyzer.stop()
            try:
                from visualizer import Analyzer
                self.analyzer = Analyzer(want)
            except Exception as e:
                self.analyzer = None
                self.viz_btn.setChecked(False)
                self.set_status(f"The visualizer couldn't start: {e}")
                return
        if self.analyzer.error:
            err = self.analyzer.error
            self.analyzer.stop()
            self.analyzer = None
            self.viz_btn.setChecked(False)
            self.set_status(f"The visualizer couldn't hear the sound. {err}")
            return
        levels = self.analyzer.update()
        self.viz.set_levels(levels)
        self.bar.set_levels(levels)

    def _bar_viz(self, on):
        self.settings["bar_visualizer"] = bool(on)
        self.bar.viz_wanted = bool(on)
        self._save_settings()
        self.bar.set_viz(on and self.viz_btn.isChecked())

    def _bar_look(self, colour, backdrop):
        self.settings["bar_colour"], self.settings["bar_backdrop"] = colour, backdrop
        self._save_settings()

    def _start_hotkeys(self):
        try:
            from win_hotkeys import HotkeyThread
        except Exception:
            return
        self._hotkeys = HotkeyThread({"Ctrl+Alt+L": self.hk_bar.emit,
                                      "Ctrl+Alt+[": self.hk_earlier.emit,
                                      "Ctrl+Alt+]": self.hk_later.emit})
        self._hotkeys.start()
        self._hotkeys.ready.wait(2)
        if self._hotkeys.failed and sys.platform == "win32":
            self.set_status("These hotkeys are taken by another app: " + ", ".join(self._hotkeys.failed))

    # ------------------------------------------------------------------ updates
    def check_updates(self, quiet):
        if not FROZEN:
            if not quiet:
                QMessageBox.information(self, "HumAlong",
                                        "You're running HumAlong from its source folder, so updates come "
                                        "from the code itself, not from installers.")
            return
        if not quiet:
            self.set_status("Checking for updates…")

        def run():
            try:
                import updater
                self.upd_event.emit("checked", (updater.latest(), quiet))
            except Exception as e:
                self.upd_event.emit("check_failed", (str(e), quiet))
        threading.Thread(target=run, daemon=True).start()

    def on_update_event(self, kind, payload):
        import updater
        if kind == "checked":
            info, quiet = payload
            self.settings["last_update_check"] = time.time()
            self._save_settings()
            skipped = quiet and self.settings.get("skip_version") == info["version"]
            if info["url"] and updater.newer_than_current(info["version"]) and not skipped:
                self.update_info = info
                self.update_btn.setText(f"⬆  Update to {info['version']}")
                self.update_btn.show()
                if quiet:
                    self.set_status(f"HumAlong {info['version']} is available. Press “⬆ Update” to install it.")
                elif not quiet:
                    self.start_update()
            elif not quiet:
                self.set_status("")
                QMessageBox.information(self, "HumAlong", f"You have the newest version ({VERSION}).")
        elif kind == "check_failed":
            err, quiet = payload
            if not quiet:
                self.set_status("")
                QMessageBox.warning(self, "HumAlong", f"Couldn't check for updates:\n{err}")
        elif kind == "progress":
            done, total = payload
            self.set_status(f"Downloading HumAlong {self.update_info['version']}… "
                            f"{done * 100 // total}%  ({done // 1_000_000} of {total // 1_000_000} MB)")
        elif kind == "downloaded":
            self.set_status("Installing the update… HumAlong closes and reopens by itself in a few seconds.")
            try:
                updater.run_installer(payload)
            except Exception as e:
                self.update_btn.setEnabled(True)
                QMessageBox.warning(self, "HumAlong", f"Couldn't start the installer:\n{e}")
                return
            QTimer.singleShot(300, self.close)
        elif kind == "download_failed":
            self.update_btn.setEnabled(True)
            self.set_status("")
            QMessageBox.warning(self, "HumAlong", f"The update download failed:\n{payload}")

    def start_update(self):
        info = self.update_info
        if not info:
            return
        notes = info["notes"]
        if len(notes) > 700:
            notes = notes[:700].rsplit("\n", 1)[0] + "\n…"
        box = QMessageBox(self)
        box.setWindowTitle("HumAlong update")
        box.setIcon(QMessageBox.Information)
        box.setText(f"HumAlong {info['version']} is available (you have {VERSION}).")
        box.setInformativeText(f"Download about {max(1, info['size'] // 1_000_000)} MB and install it now? "
                               "HumAlong closes for a moment and reopens. Your settings and lyrics are kept.")
        if notes:
            box.setDetailedText(notes)
        yes = box.addButton("Update now", QMessageBox.AcceptRole)
        box.addButton("Later", QMessageBox.RejectRole)
        skip = box.addButton("Skip this version", QMessageBox.DestructiveRole)
        box.exec()
        if box.clickedButton() is skip:
            self.settings["skip_version"] = info["version"]
            self._save_settings()
            self.update_btn.hide()
            return
        if box.clickedButton() is not yes:
            return
        self.update_btn.setEnabled(False)

        def run():
            import updater
            try:
                path = updater.download(info, progress=lambda d, t: self.upd_event.emit("progress", (d, t)))
                self.upd_event.emit("downloaded", path)
            except Exception as e:
                self.upd_event.emit("download_failed", str(e))
        threading.Thread(target=run, daemon=True).start()

    def show_about(self):
        where = "installed app" if FROZEN else "running from source"
        QMessageBox.about(self, "About HumAlong",
                          f"<b>HumAlong {VERSION}</b> ({where})<br>Sing along to any song.<br><br>"
                          "Lyrics: LRCLIB and Whisper<br>"
                          "<a href='https://github.com/MohamedAzri20/HumAlong'>github.com/MohamedAzri20/HumAlong</a>"
                          "<br>MIT licence · © 2026 Mohamed Azri")

    def _save_settings(self):
        try:
            DATA.mkdir(parents=True, exist_ok=True)
            SETTINGS_FILE.write_text(json.dumps(self.settings, indent=1), encoding="utf-8")
        except Exception:
            pass

    def closeEvent(self, e):
        self.settings["geometry"] = bytes(self.saveGeometry()).hex()
        self.settings["volume"] = int(round(self.audio.volume() * 100))
        self._save_settings()
        self.stop_live()                               # also remembers a fully heard song
        self.req += 1                                  # tells a running Whisper job to stop
        self.player.stop()
        self.bar.close()
        if self.np_thread:
            self.np_thread.stop()
        if getattr(self, "_hotkeys", None):
            self._hotkeys.stop()
        if self.analyzer:
            self.analyzer.stop()
        super().closeEvent(e)


def _mmss(s):
    s = max(0, int(s or 0))
    return f"{s // 60}:{s % 60:02d}"


def selftest():
    """Used by the build: check that every bundled piece loads inside the .exe."""
    import tempfile
    import traceback
    report, ok = [], True

    def check(name, fn):
        nonlocal ok
        try:
            report.append(f"OK    {name}: {fn()}")
        except Exception:
            ok = False
            report.append(f"FAIL  {name}:\n{traceback.format_exc()}")

    check("version", lambda: VERSION)
    check("Qt multimedia", lambda: __import__("PySide6.QtMultimedia", fromlist=["x"]).__name__)
    check("romanize", lambda: romanize_lines(["காதல்", "प्यार", "夢を見ていた", "사랑", "我爱你", "Привет"]))
    check("lrc", lambda: len(parse_lrc("[00:01.00]a\n[00:02.00]b")))

    def whisper():
        import ctranslate2
        import faster_whisper
        from pathlib import Path as P
        vad = list((P(faster_whisper.__file__).parent / "assets").glob("*.onnx"))
        assert vad, "Silero VAD model missing"
        return f"ctranslate2 {ctranslate2.__version__}, VAD {vad[0].name}"
    check("whisper", whisper)

    def ffmpeg():
        import transcriber
        exe = transcriber.find_ffmpeg()
        assert exe and Path(exe).exists(), "ffmpeg missing"
        return Path(exe).name
    check("ffmpeg", ffmpeg)
    check("now playing (winrt)", lambda: __import__(
        "winrt.windows.media.control", fromlist=["x"]).GlobalSystemMediaTransportControlsSessionManager.__name__)
    check("gpu pack module", lambda: __import__("gpu_pack").has_nvidia_driver())
    check("updater", lambda: __import__("updater").newer_than_current("999.0.0"))
    check("live + align", lambda: (__import__("live").SR, __import__("align").norm("Hello, World!")))
    check("listen (soundcard)", lambda: (__import__("soundcard").__name__, __import__("listen").CLIP_SECONDS))
    out = Path(tempfile.gettempdir()) / "humalong-selftest.txt"
    out.write_text("\n".join(report) + "\n", encoding="utf-8")
    return 0 if ok else 1


def main():
    # A windowed .exe has no console: give libraries that print progress somewhere to write
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    if sys.platform == "win32":
        try:   # own taskbar icon instead of Python's
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Azri.HumAlong")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName("HumAlong")
    app.setStyleSheet(STYLE)
    app.setQuitOnLastWindowClosed(True)
    w = HumAlong()
    w.show()
    if len(sys.argv) > 1 and Path(sys.argv[1]).is_file():
        w.load_file(sys.argv[1])               # "Open with HumAlong" / drag onto the shortcut
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
