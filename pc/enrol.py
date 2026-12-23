"""Teach Freddy your face. No photos are saved, only face signatures (lists of numbers).

    .venv\\Scripts\\python.exe enrol.py           # new enrolment (about 15 seconds)
    .venv\\Scripts\\python.exe enrol.py --add     # add more samples, e.g. with glasses or at night
    .venv\\Scripts\\python.exe enrol.py --check   # live match score, to test the threshold

Look at the camera and turn your head a little left, right, up and down while it collects samples.
"""
import sys
import time

import cv2
import numpy as np

from freddy.config import Config
from freddy.presence import FACES_PATH, FaceMatcher

SAMPLES = 24


def freddy_camera(cfg, paused):
    """Ask a running Freddy to let go of the camera (or take it back). Returns its old setting, or None."""
    try:
        import requests
        url = f"http://127.0.0.1:{cfg['port']}"
        old = requests.get(url + "/api/state", timeout=2).json()["presence"]["camera_paused"]
        requests.post(url + "/api/settings", json={"camera_paused": paused}, headers={"X-Freddy": "1"}, timeout=2)
        return old
    except Exception:
        return None          # Freddy is not running


def main():
    cfg = Config()
    was_paused = freddy_camera(cfg, True)
    if was_paused is not None:
        print("Freddy is running: pausing its camera while you enrol.")
        time.sleep(3)
    try:
        run(cfg)
    finally:
        if was_paused is False:
            freddy_camera(cfg, False)


def run(cfg):
    add, check = "--add" in sys.argv, "--check" in sys.argv
    matcher = FaceMatcher(cfg["match_threshold"])
    print("Opening the camera...")
    cap = cv2.VideoCapture(int(cfg["camera_index"]), cv2.CAP_DSHOW)
    if not cap.isOpened():
        sys.exit(f"Camera {cfg['camera_index']} could not be opened (is another app using it?)")
    sigs, last = [], 0.0
    title = "Freddy - " + ("match check (press Q to quit)" if check else "enrolment (press Q to cancel)")
    deadline = time.time() + 90
    while time.time() < deadline:
        ok, frame = cap.read()
        if not ok:
            continue
        view = frame.copy()
        faces = matcher.faces(frame)
        msg = ""
        if len(faces) == 1:
            x, y, w, h = map(int, faces[0][:4])
            cv2.rectangle(view, (x, y), (x + w, y + h), (80, 220, 120), 2)
            if check:
                score, _ = matcher.best_score(frame)
                ok_match = score is not None and score >= matcher.threshold
                msg = f"score {score:.2f} ({'YOU' if ok_match else 'not matched'})"
            elif time.time() - last > 0.45 and faces[0][-1] > 0.9:
                sigs.append(matcher.signature(frame, faces[0]))
                last = time.time()
        elif len(faces) > 1:
            msg = "only one face, please"
        else:
            msg = "no face found"
        if not check:
            msg = f"{len(sigs)}/{SAMPLES} samples - turn your head slowly  {msg}"
        cv2.putText(view, msg, (12, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (255, 255, 255), 2)
        cv2.imshow(title, view)
        if cv2.waitKey(1) & 0xFF in (ord("q"), 27):
            break
        if not check and len(sigs) >= SAMPLES:
            break
    cap.release()
    cv2.destroyAllWindows()
    if check:
        return
    if len(sigs) < 8:
        sys.exit(f"Only {len(sigs)} samples collected; nothing saved. Try again facing the camera.")
    new = np.stack(sigs)
    if add and FACES_PATH.exists():
        new = np.concatenate([np.load(FACES_PATH), new])
    FACES_PATH.parent.mkdir(parents=True, exist_ok=True)
    np.save(FACES_PATH, new)
    print(f"Saved {len(new)} face signatures to {FACES_PATH}. Freddy picks them up within a few seconds.")


if __name__ == "__main__":
    main()
