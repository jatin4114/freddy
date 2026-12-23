"""Voice commands: "Freddy, snooze", "Freddy, remind me in 20 minutes to ...", "Freddy, lights off".

The microphone is read in memory. A simple loudness detector cuts out each spoken phrase; Whisper (faster-whisper,
on the CPU) turns it into text locally; only phrases that start with "Freddy" are acted on. Nothing is recorded
or sent anywhere.
"""
import logging
import queue
import re
import threading
import time

import numpy as np

log = logging.getLogger("freddy.listen")
logging.getLogger("faster_whisper").setLevel(logging.WARNING)   # it logs every phrase
logging.getLogger("httpx").setLevel(logging.WARNING)
SR = 16000
FRAME = 480                                    # 30 ms
WAKE = re.compile(r"\b(freddy|freddie|freddi|fredy|fredi|fready)\b[\s,.!?:-]*", re.I)


class Listener(threading.Thread):
    def __init__(self, app):
        super().__init__(daemon=True, name="listen")
        self.app = app
        self.status = "off"
        self.last_heard = None         # (time, text) of the last command, for the dashboard
        self._model = None
        self._q = queue.Queue(maxsize=8)
        self._armed_until = 0.0        # after a bare "Freddy", the next phrase is the command
        self._floor = 0.003            # background loudness, kept while the mic is paused for speech
        self._announced = False

    def _mic(self):
        import sounddevice as sd
        want = (self.app.cfg.get("mic") or "").lower()
        if want:
            for i, d in enumerate(sd.query_devices()):
                if d["max_input_channels"] > 0 and want in d["name"].lower() and d["hostapi"] == 0:
                    return i
        return None

    def _load(self):
        name = self.app.cfg.get("whisper_model") or "base.en"
        if self._model is None or getattr(self, "_model_name", None) != name:     # picked another one in the settings
            from faster_whisper import WhisperModel
            self.status = f"loading {name}"
            self._model = WhisperModel(name, device="cpu", compute_type="int8")
            self._model_name = name
        return self._model

    def run(self):
        threading.Thread(target=self._worker, daemon=True, name="whisper").start()
        while True:
            if not self.app.cfg.get("voice_commands"):
                self.status = "off"
                time.sleep(3)
                continue
            try:
                self._load()
                self._capture()
            except Exception as e:
                log.warning("voice commands stopped: %s", e)
                self.status = f"error: {e}"
                time.sleep(30)

    def _capture(self):
        """Listen until voice commands are turned off or Freddy is about to speak (voice.mic_pause). The stream is
        only open while holding voice.pa_lock, because playback restarts PortAudio and would free it under us."""
        import sounddevice as sd
        voice = self.app.voice
        while voice.mic_pause.is_set():
            time.sleep(0.05)
        frames, speech, silent, floor = [], False, 0, self._floor
        preroll = []
        with voice.pa_lock, sd.InputStream(samplerate=SR, channels=1, dtype="float32", blocksize=FRAME,
                                           device=self._mic()) as stream:
            if not self._announced:
                log.info("listening for 'Freddy' on %s", self.app.cfg.get("mic") or "the default microphone")
                self._announced = True
            self.status = "listening"
            while self.app.cfg.get("voice_commands") and not voice.mic_pause.is_set():
                block, _ = stream.read(FRAME)
                x = block[:, 0].copy()
                if self.app.voice.speaking.locked():           # do not hear ourselves
                    frames, speech, preroll = [], False, []
                    continue
                rms = float(np.sqrt(np.mean(x * x)))
                if not speech:
                    floor = self._floor = 0.995 * floor + 0.005 * rms   # follows the room's background noise
                    preroll = (preroll + [x])[-10:]
                    if rms > max(floor * 3.5, 0.01):
                        speech, frames, silent = True, preroll[:], 0
                    continue
                frames.append(x)
                silent = silent + 1 if rms < max(floor * 2, 0.006) else 0
                if silent > 27 or len(frames) > 8 * SR // FRAME:  # 0.8 s quiet, or 8 s long
                    audio = np.concatenate(frames)
                    speech, frames = False, []
                    if 0.4 * SR < len(audio):
                        try:
                            self._q.put_nowait(audio)
                        except queue.Full:
                            pass

    def _worker(self):
        while True:
            audio = self._q.get()
            try:
                segs, _ = self._load().transcribe(audio, language="en", beam_size=1, vad_filter=False,
                                                  initial_prompt="Freddy, snooze. Freddy, stop. Freddy, lights on.")
                text = " ".join(s.text for s in segs).strip()
            except Exception as e:
                log.warning("whisper failed: %s", e)
                continue
            if not text:
                continue
            m = WAKE.search(text)
            if m and m.start() <= 12:
                command = text[m.end():].strip(" .,!?")
            elif time.time() < self._armed_until:
                command = text.strip(" .,!?")
            else:
                continue
            if not command:
                self._armed_until = time.time() + 6
                self.app.voice.speak(self.app.t("Haan?", "Yes?"))
                continue
            self._armed_until = 0
            log.info("heard: %s", command)
            self.last_heard = (time.time(), command)
            threading.Thread(target=self.app.voice_command, args=(command,), daemon=True).start()
