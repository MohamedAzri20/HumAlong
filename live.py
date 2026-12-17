"""Live listening with Whisper: hears the PC's sound (or the mic) and turns it into lines of text
a couple of seconds after they're sung. Used for:
  - captions when a song has no lyrics anywhere (new, unreleased or AI-made songs)
  - timing pasted lyrics while the song plays
  - checking that YouTube lyrics line up (auto-sync)
Everything stays on this PC.
"""
import sys
import threading
import time

SR = 16000                  # Whisper's rate
DEVICE_SR = 48000           # what we ask Windows for; 48000 / 16000 = 3
JUNK = ("thank you for watching", "thanks for watching", "subscribe", "subtitles by",
        "amara.org", "please like", "www.", ".com", "transcribed by", "copyright")


class AudioTap(threading.Thread):
    """Keeps the last `keep` seconds of sound in memory, with the clock time of every sample."""

    def __init__(self, source="pc", keep=30):
        super().__init__(daemon=True)
        self.source, self.keep = source, keep
        self.chunks, self.total = [], 0          # 16 kHz float32 pieces; samples written so far
        self.dropped = 0                          # samples trimmed off the front
        self.t0 = None                            # monotonic time of sample 0
        self.error = None
        self.ready = threading.Event()
        self._stop = threading.Event()
        self._lock = threading.Lock()

    def stop(self):
        self._stop.set()

    def run(self):
        import numpy as np
        try:
            import soundcard as sc
        except ImportError:
            self.error = ("Listening needs the 'soundcard' package, which isn't installed here. "
                          "Run setup.bat again (or use the installed HumAlong).")
            self.ready.set()
            return
        try:
            if sys.platform == "win32":
                import ctypes
                ctypes.windll.ole32.CoInitializeEx(None, 0)
            if self.source == "pc":
                dev = sc.get_microphone(id=str(sc.default_speaker().name), include_loopback=True)
                channels = 2
            else:
                dev = sc.default_microphone()
                channels = 1
            ctx = dev.recorder(samplerate=DEVICE_SR, channels=channels, blocksize=1024)
            rec = ctx.__enter__()
        except Exception as e:
            self.error = f"Couldn't open {'the PC sound' if self.source == 'pc' else 'the microphone'}: {e}"
            self.ready.set()
            return
        leftover = np.zeros(0, dtype="float32")
        try:
            self.t0 = time.monotonic()
            self.ready.set()
            while not self._stop.is_set():
                data = rec.record(numframes=4800)
                now = time.monotonic()
                if data is None or len(data) == 0:
                    # PC sound sends nothing while silent: keep the timeline honest with zeros
                    self._pad_to(now)
                    time.sleep(0.02)
                    continue
                mono = data.mean(axis=1) if data.ndim == 2 else data
                mono = np.concatenate([leftover, mono.astype("float32")])
                usable = len(mono) - len(mono) % 3
                leftover = mono[usable:]
                down = mono[:usable].reshape(-1, 3).mean(axis=1)
                self._pad_to(now - len(down) / SR)
                self._append(down)
        except Exception as e:
            self.error = f"Listening stopped: {e}"
        finally:
            try:
                ctx.__exit__(None, None, None)
            except Exception:
                pass

    def _pad_to(self, when):
        import numpy as np
        if self.t0 is None:
            return
        gap = int((when - self.t0) * SR) - self.total
        if gap > SR // 5:
            self._append(np.zeros(gap, dtype="float32"))

    def _append(self, arr):
        with self._lock:
            self.chunks.append(arr)
            self.total += len(arr)
            held = self.total - self.dropped
            while held - len(self.chunks[0]) > self.keep * SR:
                held -= len(self.chunks[0])
                self.dropped += len(self.chunks.pop(0))

    def snapshot(self, seconds):
        """(audio, monotonic time of its first sample) for the last `seconds`."""
        import numpy as np
        with self._lock:
            if not self.chunks:
                return np.zeros(0, dtype="float32"), time.monotonic()
            audio = np.concatenate(self.chunks)
            start = self.dropped
        n = int(seconds * SR)
        if len(audio) > n:
            start += len(audio) - n
            audio = audio[-n:]
        return audio, self.t0 + start / SR


class LiveListener(threading.Thread):
    """Calls on_line(text, start_monotonic, end_monotonic) for each line heard.

    Every `step` seconds it transcribes the last `window` seconds and keeps only words that ended
    at least `settle` seconds ago (the end of the window is still changing), so each word is
    reported once. Words are grouped into lines at pauses or every few words."""

    def __init__(self, source, on_line, on_status=lambda s: None, on_error=lambda s: None,
                 window=10.0, step=1.5, settle=1.2, transcribe_fn=None, tap=None):
        super().__init__(daemon=True)
        self.source = source
        self.on_line, self.on_status, self.on_error = on_line, on_status, on_error
        self.window, self.step, self.settle = window, step, settle
        self.transcribe_fn, self.tap = transcribe_fn, tap
        self.language = None
        self._stop = threading.Event()

    def stop(self):
        self._stop.set()

    def stopped(self):
        return self._stop.is_set()

    def _default_transcriber(self):
        import transcriber
        model, device = transcriber.get_live_model(self.on_status)
        self.on_status(f"Listening with Whisper on the {device}…")

        def run(audio):
            segments, info = model.transcribe(
                audio, language=self.language, beam_size=1 if device == "CPU" else 3,
                word_timestamps=True, condition_on_previous_text=False,
                vad_filter=True, vad_parameters={"threshold": 0.3, "min_silence_duration_ms": 600},
                no_speech_threshold=0.6)
            return list(segments), info
        return run

    def run(self):
        import numpy as np
        tap = self.tap or AudioTap(self.source)
        own_tap = self.tap is None
        try:
            if own_tap:
                tap.start()
            tap.ready.wait(10)
            if tap.error:
                return self.on_error(tap.error)
            fn = self.transcribe_fn or self._default_transcriber()
            committed = 0.0                   # monotonic end of the last word already reported
            pending = []                      # [(word, start, end)]
            next_run = time.monotonic() + self.step
            while not self._stop.is_set():
                wait = next_run - time.monotonic()
                if wait > 0:
                    self._stop.wait(wait)
                    continue
                next_run = time.monotonic() + self.step
                if tap.error:
                    return self.on_error(tap.error)
                audio, t_start = tap.snapshot(self.window)
                if len(audio) < SR * 2:
                    continue
                audio_end = t_start + len(audio) / SR
                if float(np.abs(audio).max()) < 0.005:          # silence
                    pending = self._flush(pending)
                    continue
                segments, info = fn(audio)
                if self.language is None and getattr(info, "language_probability", 0) > 0.85:
                    self.language = info.language
                for seg in segments:
                    text = (getattr(seg, "text", "") or "").strip().lower()
                    if any(j in text for j in JUNK):
                        continue
                    if getattr(seg, "no_speech_prob", 0) > 0.6 and getattr(seg, "avg_logprob", 0) < -1.0:
                        continue
                    for w in (getattr(seg, "words", None) or []):
                        ws, we = t_start + w.start, t_start + w.end
                        if we > audio_end - self.settle or ws < committed - 0.05:
                            continue
                        if pending and (ws - pending[-1][2] > 0.7 or len(pending) >= 9):
                            pending = self._flush(pending)
                        pending.append((w.word, ws, we))
                        committed = we
                if pending and (audio_end - self.settle) - pending[-1][2] > 1.0:
                    pending = self._flush(pending)
            self._flush(pending)
        except Exception as e:
            self.on_error(f"Live listening failed: {e}")
        finally:
            if own_tap:
                tap.stop()

    def _flush(self, pending):
        if pending:
            text = "".join(w for w, _, _ in pending).strip()
            if text:
                self.on_line(text, pending[0][1], pending[-1][2])
        return []
