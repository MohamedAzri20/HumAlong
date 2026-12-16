"""Global hotkeys with Windows' own RegisterHotKey.

Unlike a keyboard hook, this doesn't see every keypress: Windows only tells us when
one of *our* combinations is pressed, so typing elsewhere never waits on this app.
"""
import sys
import threading

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
MODS = {"alt": MOD_ALT, "ctrl": MOD_CONTROL, "control": MOD_CONTROL, "shift": MOD_SHIFT,
        "meta": MOD_WIN, "win": MOD_WIN, "windows": MOD_WIN}
NAMED_KEYS = {
    "space": 0x20, "tab": 0x09, "return": 0x0D, "enter": 0x0D, "esc": 0x1B, "escape": 0x1B,
    "backspace": 0x08, "del": 0x2E, "delete": 0x2E, "ins": 0x2D, "insert": 0x2D,
    "home": 0x24, "end": 0x23, "pgup": 0x21, "pgdown": 0x22, "left": 0x25, "up": 0x26,
    "right": 0x27, "down": 0x28, "print": 0x2C, "pause": 0x13,
    ",": 0xBC, "-": 0xBD, ".": 0xBE, "/": 0xBF, ";": 0xBA, "=": 0xBB, "[": 0xDB, "\\": 0xDC,
    "]": 0xDD, "'": 0xDE, "`": 0xC0,
}


def parse(combo):
    """'Ctrl+Alt+R' -> (modifiers, virtual-key) or None if it can't be mapped."""
    parts = [p.strip() for p in combo.split("+") if p.strip()]
    if not parts:
        return None
    mods = 0
    for p in parts[:-1]:
        m = MODS.get(p.lower())
        if m is None:
            return None
        mods |= m
    key = parts[-1]
    k = key.lower()
    if len(key) == 1 and key.isascii() and key.isalnum():
        vk = ord(key.upper())
    elif k.startswith("f") and k[1:].isdigit() and 1 <= int(k[1:]) <= 24:
        vk = 0x70 + int(k[1:]) - 1
    elif k in NAMED_KEYS:
        vk = NAMED_KEYS[k]
    else:
        return None
    return mods, vk


class HotkeyThread(threading.Thread):
    """Registers hotkeys on its own thread and calls back when one is pressed.
    bindings: {combo_text: callback}. After start(), .failed lists combos Windows refused
    (usually because another app already owns them)."""

    def __init__(self, bindings):
        super().__init__(daemon=True)
        self.bindings = list(bindings.items())
        self.failed = []
        self.ready = threading.Event()
        self._tid = None

    def run(self):
        if sys.platform != "win32":
            self.failed = [c for c, _ in self.bindings]
            self.ready.set()
            return
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._tid = kernel32.GetCurrentThreadId()
        callbacks = {}
        for i, (combo, cb) in enumerate(self.bindings, start=1):
            parsed = parse(combo)
            if parsed and user32.RegisterHotKey(None, i, parsed[0] | MOD_NOREPEAT, parsed[1]):
                callbacks[i] = cb
            else:
                self.failed.append(combo)
        self.ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY and msg.wParam in callbacks:
                try:
                    callbacks[msg.wParam]()
                except Exception:
                    pass
        for i in callbacks:
            user32.UnregisterHotKey(None, i)

    def stop(self):
        if self._tid and sys.platform == "win32":
            import ctypes
            ctypes.windll.user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
            self.join(timeout=2)
