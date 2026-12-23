"""Watches the webcam a few times a second and reports when the enrolled face arrives.

Frames are checked in memory and dropped. Only the face signature from enrol.py is stored.
While the dashboard's live view is open, the newest frame (with face boxes) is kept in memory for it, never on disk.
"""
import logging
import threading
import time

import cv2
import numpy as np

from .config import DATA, MODELS

log = logging.getLogger("freddy.presence")
FACES_PATH = DATA / "face_signatures.npy"
DETECTOR = MODELS / "face_detection_yunet_2023mar.onnx"
RECOGNIZER = MODELS / "face_recognition_sface_2021dec.onnx"


class FaceMatcher:
    def __init__(self, threshold=0.40):
        self.detector = cv2.FaceDetectorYN.create(str(DETECTOR), "", (320, 320), 0.85, 0.3, 50)
        self.recognizer = cv2.FaceRecognizerSF.create(str(RECOGNIZER), "")
        self.threshold = threshold
        self.refs = None
        self.reload()

    def reload(self):
        self.refs = None
        if FACES_PATH.exists():
            refs = np.load(FACES_PATH).astype(np.float32)
            self.refs = refs / np.linalg.norm(refs, axis=1, keepdims=True)

    @property
    def enrolled(self):
        return self.refs is not None and len(self.refs) > 0

    def faces(self, frame):
        h, w = frame.shape[:2]
        self.detector.setInputSize((w, h))
        _, found = self.detector.detect(frame)
        return [] if found is None else list(found)

    def signature(self, frame, face):
        aligned = self.recognizer.alignCrop(frame, face)
        feat = self.recognizer.feature(aligned).flatten().astype(np.float32)
        return feat / np.linalg.norm(feat)

    def scored_faces(self, frame):
        """[(box x, y, w, h), similarity to the enrolled face] for every face in the frame."""
        if not self.enrolled:
            return []
        return [((int(f[0]), int(f[1]), int(f[2]), int(f[3])), float(np.max(self.refs @ self.signature(frame, f))))
                for f in self.faces(frame)]

    def best_score(self, frame):
        """Highest similarity between any face in the frame and the enrolled signatures."""
        if not self.enrolled:
            return None, 0
        found = self.faces(frame)
        best = 0.0
        for face in found:
            best = max(best, float(np.max(self.refs @ self.signature(frame, face))))
        return best, len(found)


class Presence(threading.Thread):
    def __init__(self, cfg, on_arrival, fps=3):
        super().__init__(daemon=True, name="presence")
        self.cfg = cfg
        self.on_arrival = on_arrival
        self.period = 1.0 / fps
        self.matcher = FaceMatcher(cfg["match_threshold"])
        self.last_seen = None          # epoch seconds when the user was last recognised
        self.last_seen_close = None    # ... with a face big enough to be at the desk (not lying in bed)
        self._close_streak = 0
        self.last_face_frac = None     # how tall the recognised face was, as a share of the frame
        self.quiet = False             # set at night: camera released, light off
        self.status = "starting"
        self._cap = None
        self._streak = 0
        self._stop = threading.Event()
        # live view on the dashboard
        self._view_until = 0.0
        self._jpeg, self._jpeg_seq = None, 0
        self._jpeg_cond = threading.Condition()
        self._boxes, self._matched_at = [], 0.0

    def want_view(self):
        """Called by each open live view; frames are drawn and encoded only while one is open."""
        self._view_until = time.time() + 3

    @property
    def viewing(self):
        return time.time() < self._view_until

    def next_jpeg(self, after_seq, timeout=2.0):
        """The newest frame newer than `after_seq`, as (seq, jpeg bytes), or (after_seq, None) on timeout."""
        with self._jpeg_cond:
            self._jpeg_cond.wait_for(lambda: self._jpeg_seq != after_seq, timeout)
            return (self._jpeg_seq, self._jpeg) if self._jpeg_seq != after_seq else (after_seq, None)

    def _publish(self, frame):
        name = self.cfg.get("user_name", "you")
        for (x, y, w, h), score in self._boxes:
            ok = score >= self.matcher.threshold
            color = (80, 190, 90) if ok else (40, 150, 240)
            cv2.rectangle(frame, (x, y), (x + w, y + h), color, 2)
            label = f"{name} {score:.2f}" if ok else f"? {score:.2f}"
            cv2.putText(frame, label, (x, max(18, y - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2, cv2.LINE_AA)
        cv2.putText(frame, time.strftime("%H:%M:%S"), (10, frame.shape[0] - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                    (255, 255, 255), 1, cv2.LINE_AA)
        ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 72])
        if ok:
            with self._jpeg_cond:
                self._jpeg, self._jpeg_seq = buf.tobytes(), self._jpeg_seq + 1
                self._jpeg_cond.notify_all()

    @property
    def present(self):
        return self.last_seen is not None and time.time() - self.last_seen < 120

    def stop(self):
        self._stop.set()

    def _release(self):
        if self._cap is not None:
            self._cap.release()
            self._cap = None

    def run(self):
        retry_at = 0
        while not self._stop.is_set():
            if self.cfg["camera_paused"] or self.quiet or not self.matcher.enrolled:
                self._release()
                self.status = ("paused" if self.cfg["camera_paused"] else "night quiet" if self.quiet
                               else "not enrolled: run enrol.py")
                if not self.matcher.enrolled or self.cfg["camera_paused"]:
                    self.matcher.reload()      # picks up enrol.py runs made while the camera is free
                time.sleep(2)
                continue
            if self._cap is not None and self._cap_index != int(self.cfg["camera_index"]):
                self._release()                # a different camera was picked in the settings
            if self._cap is None:
                if time.time() < retry_at:
                    time.sleep(1)
                    continue
                cap = cv2.VideoCapture(int(self.cfg["camera_index"]), cv2.CAP_DSHOW)
                ok, _ = cap.read() if cap.isOpened() else (False, None)
                if not ok:
                    cap.release()
                    self.status = "camera busy or missing, retrying"
                    log.warning("camera %s could not be opened", self.cfg["camera_index"])
                    retry_at = time.time() + 30
                    continue
                self._cap = cap
                self._cap_index = int(self.cfg["camera_index"])
                self.status = "watching"
            t0 = time.time()
            ok, frame = self._cap.read()
            if not ok:
                self._release()
                retry_at = time.time() + 10
                continue
            self.matcher.threshold = float(self.cfg["match_threshold"])
            viewing = self.viewing
            match_now = not viewing or t0 - self._matched_at >= self.period   # recognition stays at 3 a second
            if match_now:
                self._matched_at = t0
                self._boxes = self.matcher.scored_faces(frame)
                self._frame_h = frame.shape[0]
            if viewing:
                self._publish(frame)
            del frame
            if match_now:
                score = max((sc for _, sc in self._boxes), default=0.0)
                mine = [b for b, sc in self._boxes if sc >= self.matcher.threshold]
                frac = max((b[3] / self._frame_h for b in mine), default=None)
                if frac is not None:
                    self.last_face_frac = round(frac, 3)
                if frac is not None and frac >= float(self.cfg.get("desk_face_min", 0.20)):
                    self._close_streak += 1
                    if self._close_streak >= 3:
                        self.last_seen_close = time.time()
                else:
                    self._close_streak = 0
                if score >= self.matcher.threshold:
                    self._streak += 1
                    if self._streak >= 2:            # two frames in a row, to avoid one-off false matches
                        now = time.time()
                        away = None if self.last_seen is None else now - self.last_seen
                        self.last_seen = now
                        if away is None or away >= float(self.cfg["greet_after_away_min"]) * 60:
                            log.info("arrival after %s s (score %.2f)", None if away is None else int(away), score)
                            threading.Thread(target=self.on_arrival, args=(away,), daemon=True).start()
                else:
                    self._streak = 0
            time.sleep(max(0.0, (1 / 15 if viewing else self.period) - (time.time() - t0)))
        self._release()
