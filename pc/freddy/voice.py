"""Speech with the local Kokoro model, played on Freddy's speaker (cfg alarm_speaker) when it is connected,
otherwise on the current default speaker."""
import atexit
import logging
import re
import threading

import numpy as np
import sounddevice as sd

log = logging.getLogger("freddy.voice")
DEVANAGARI = re.compile(r"[ऀ-ॿ]")


class Voice:
    def __init__(self, cfg):
        self.cfg = cfg
        self._tts = None
        self._load_lock = threading.Lock()
        self._synth_lock = threading.Lock()    # Kokoro reads its voice file lazily; two threads at once corrupt the read
        self.speaking = threading.Lock()
        # PortAudio is shut down and restarted before each playback (refresh_devices). Any stream still open at that
        # moment is freed under its owner, and closing it later corrupts the heap and kills the process (it did, from
        # 15 Dec 2026, once voice commands kept the mic open). So: whoever opens a stream holds pa_lock while it is
        # open, and the microphone listener lets go as soon as mic_pause is set.
        self.pa_lock = threading.Lock()
        self.mic_pause = threading.Event()
        atexit.register(self._release_audio)   # runs before sounddevice's own exit hook, which shuts PortAudio down

    def _release_audio(self):
        """At exit: make the listener close the microphone before PortAudio is shut down."""
        self.mic_pause.set()
        self.pa_lock.acquire(timeout=3)        # kept: nothing may open a stream after this

    def _engine(self):
        with self._load_lock:
            if self._tts is None:
                from kokoro_onnx import Kokoro
                d = self.cfg["kokoro_dir"].rstrip("/\\")
                self._tts = Kokoro(f"{d}/kokoro-v1.0.onnx", f"{d}/voices-v1.0.bin")
            return self._tts

    def synth(self, text):
        voice = self.cfg["voice"]
        lang = "hi" if DEVANAGARI.search(text) else "en-gb" if voice[:1] == "b" else "en-us"
        if lang != "hi" and voice[:2] in ("hf", "hm"):
            voice = "am_michael"           # a Hindi voice reading Latin text sounds broken
        if lang != "hi" and self.cfg.get("user_name_spoken"):
            text = re.sub(rf"\b{re.escape(self.cfg['user_name'])}\b", self.cfg["user_name_spoken"], text)
        engine = self._engine()
        with self._synth_lock:
            x, sr = engine.create(text, voice=voice, speed=float(self.cfg["voice_speed"]), lang=lang)
        x = np.asarray(x, dtype=np.float32)
        peak = float(np.max(np.abs(x))) or 1.0
        x = x / peak * 0.9
        fade = min(len(x) // 10, int(0.02 * sr))
        if fade:
            x[:fade] *= np.linspace(0, 1, fade)
            x[-fade:] *= np.linspace(1, 0, fade)
        lead = np.zeros(int(0.25 * sr), dtype=np.float32)   # Bluetooth speakers clip the first moment
        return np.concatenate([lead, x]), sr

    def speak(self, text):
        """Say text on the default output. Blocks until done; skips if already speaking."""
        if not text:
            return False
        try:
            x, sr = self.synth(text)
        except Exception as e:
            log.exception("speech synthesis failed: %s", e)
            return False
        if self.play(x, sr):
            log.info("said: %s", text)
            return True
        return False

    def _output(self):
        """sounddevice index of Freddy's speaker if it is connected (MME names are cut to 31 characters); else None,
        the default. Call with pa_lock held, after refresh_devices."""
        want = (self.cfg.get("alarm_speaker") or "").lower()
        if not want:
            return None
        for i, d in enumerate(sd.query_devices()):
            if d["max_output_channels"] > 0 and d["hostapi"] == 0 and want in d["name"].lower() \
                    and "hands-free" not in d["name"].lower():
                return i
        return None

    def play(self, x, sr):
        if not self.speaking.acquire(blocking=False):
            log.info("already speaking, skipped")
            return False
        self.mic_pause.set()                       # ask the listener to close the microphone
        try:
            if not self.pa_lock.acquire(timeout=5):
                log.warning("the microphone did not let go of the audio system; playing without a device refresh")
                sd.play(x, sr)
                sd.wait()
                return True
            try:
                refresh_devices()
                sd.play(x, sr, device=self._output())
                sd.wait()
                return True
            finally:
                self.pa_lock.release()
        except Exception as e:
            log.exception("playback failed: %s", e)
            return False
        finally:
            self.mic_pause.clear()
            self.speaking.release()


def refresh_devices():
    """Re-read the device list so a newly connected speaker or a changed default is used.
    Only call it while holding Voice.pa_lock: it frees every open stream."""
    try:
        sd._terminate()
        sd._initialize()
    except Exception:
        pass
