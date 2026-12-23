"""Keeps Freddy running: starts `python -m freddy` and starts it again if it ever exits.

Freddy is started with pythonw (no console), so a crash would otherwise go unnoticed until the morning alarm
did not ring. On 15 Dec 2026 a webcam/audio driver reset crashed the process (heap corruption in ntdll); this
brings it back within seconds and writes the exit code to data\\supervise.log.

It must not write to data\\freddy.log: an open handle here stops the app's RotatingFileHandler from renaming
the full file on Windows, and from then on every line Freddy logs is lost (found 20 Dec 2026).

tools\\stop-freddy.ps1 stops this process too (its command line contains "-m freddy").
"""
import logging
import subprocess
import sys
import time
from pathlib import Path

from .config import DATA

ROOT = Path(__file__).resolve().parent.parent


def main():
    DATA.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=DATA / "supervise.log", encoding="utf-8", level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    log = logging.getLogger("freddy.supervise")
    exe = Path(sys.prefix) / "Scripts" / Path(sys.executable).name    # the venv's own python(w).exe
    if not exe.exists():
        exe = Path(sys.executable)
    crashes = []
    while True:
        started = time.time()
        code = subprocess.call([str(exe), "-m", "freddy"], cwd=ROOT)
        ran = time.time() - started
        now = time.time()
        crashes = [t for t in crashes if now - t < 600] + [now]
        log.error("Freddy exited with code %s (0x%08X) after %d s; starting it again", code, code & 0xFFFFFFFF, ran)
        # a quick pause; longer if it keeps failing, so a broken start does not spin
        time.sleep(5 if len(crashes) < 5 else 120)


if __name__ == "__main__":
    main()
