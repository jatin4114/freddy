"""Bedtime check: try everything tomorrow's alarm needs while you can still fix it, and tell the phone.

YouTube is opened muted and off-screen in the alarm's own Chrome profile, exactly as the alarm does it.
"""
import json
import logging
import subprocess
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from . import audio_devices as audio
from . import youtube
from .alarm import BROWSER_PROFILE, BROWSERS, CHROME_FLAGS

log = logging.getLogger("freddy.check")


class AlarmCheck:
    def __init__(self, app):
        self.app = app
        self.running = False
        try:                           # {"at", "ok", "items": [{"name", "ok", "detail"}], "summary"}
            self.last = json.loads(app.db.get("alarm_check_last") or "null")
        except ValueError:
            self.last = None

    def run(self, notify=True):
        if self.running or self.app.alarm.state == "ringing":
            return self.last
        self.running = True
        try:
            items = []

            def add(name, ok, detail):
                items.append({"name": name, "ok": bool(ok), "detail": detail})

            app, cfg, now = self.app, self.app.cfg, datetime.now()
            nxt = app.next_alarm(now)
            add("Alarm", nxt is not None, f"next {app.fmt_when(nxt, now)}" if nxt else "off")
            if nxt and nxt - now > timedelta(hours=20):
                items[-1]["detail"] += " (not tomorrow morning)"
            self._speaker(add)
            self._lights(add)
            self._youtube(add)
            p = app.presence
            add("Camera", p.matcher.enrolled,
                ("paused now: it resumes by itself before the alarm" if cfg["camera_paused"] else "ready")
                if p.matcher.enrolled else "face not enrolled")
            if cfg.get("alarm_stop_mode") == "desk" and not items[-1]["ok"]:
                items[-1]["detail"] += ": desk mode will fall back to the Stop button"
            if app.cloud.enabled:
                add("Phone backup", app.cloud.phone_active(),
                    f"phone app seen {app.cloud.phone_seen:%a %H:%M}" if app.cloud.phone_seen else "phone app not seen")
            bad = [i for i in items if not i["ok"]]
            when = f"{nxt:%H:%M}" if nxt else "?"
            summary = (f"All set for {when}: " + ", ".join(i["name"].lower() for i in items) + " checked." if not bad else
                       f"Alarm check for {when}: " + "; ".join(f"{i['name']} - {i['detail']}" for i in bad))
            self.last = {"at": now.isoformat(timespec="seconds"), "ok": not bad, "items": items, "summary": summary}
            app.db.set("alarm_check_last", json.dumps(self.last))
            app.db.log("alarm check", summary)
            log.info("alarm check: %s", summary)
            if notify:
                app.ntfy.send(summary, title=f"{cfg['name']}: alarm check", priority=2 if not bad else 4,
                              tags=["white_check_mark" if not bad else "warning"])
            return self.last
        finally:
            self.running = False

    def _speaker(self, add):
        name = self.app.cfg["alarm_speaker"]
        try:
            st = audio.speaker_status(name)
            if not st["found"]:
                return add("Speaker", False, f"{name} is not paired with this PC")
            cfg = self.app.cfg
            if not st["connected"]:
                ok = audio.connect_speaker(name, wait=15)
                audio.restore_bt()
                if not ok:
                    fb = audio.find_speaker(cfg.get("fallback_speaker"))
                    lo, hi = cfg.get("alarm_volume_other") or [10, 100]
                    where = f"it will play on {fb['name']} ({lo}-{hi}%)" if fb else "it will play on the default speaker"
                    return add("Speaker", False, f"{name} did not connect: is it switched on? Freddy tries again at "
                                                 f"the alarm; otherwise {where}")
            d = audio.find_speaker(name)
            level, muted = audio.get_volume(d["id"])
            lo, hi = cfg.get("alarm_volume_speaker") or [8, 20]
            add("Speaker", True, f"{d['name']} connects; the alarm climbs from {lo}% to {hi}% over "
                                 f"{cfg.get('alarm_ramp_min', 3)} min")
        except Exception as e:
            add("Speaker", False, f"error: {e}")

    def _lights(self, add):
        lights = self.app.lights
        if not lights.macs:
            return
        st = lights.status()
        bad = [s for s in st if not s["ok"]]
        add("Lights", not bad, f"{len(st) - len(bad)} of {len(st)} answer" + (" (switched off at the wall?)" if bad else ""))

    def _youtube(self, add):
        cfg = self.app.cfg
        list_id = cfg.get("youtube_playlist")
        if not list_id:
            return
        if self.app.alarm.busy():              # the check shares the alarm's Chrome profile and closes its windows
            return add("YouTube", True, "not tried: the alarm has YouTube open right now")
        exe = next((b for b in BROWSERS if Path(b).exists()), None)
        if not exe:
            return add("YouTube", False, "Chrome not found")
        ids = self.app.alarm._playlist_ids(list_id)
        if not ids:
            return add("YouTube", False, "could not read the playlist")
        self.app.alarm._close_window()
        port = youtube.free_port()
        subprocess.Popen([exe, f"--app={youtube.watch_url(list_id, ids[0])}", f"--remote-debugging-port={port}",
                          f"--user-data-dir={BROWSER_PROFILE}", "--mute-audio", "--window-position=-3000,0",
                          "--window-size=640,460", *CHROME_FLAGS])
        end = time.time() + 60
        player = youtube.Player(port, running=lambda: time.time() < end, volume=lambda: 0, on_song=lambda *a: None)
        player.start()
        result = None
        while time.time() < end:
            if player.status == "playing":
                result = (True, f"plays ({player.title[:40]})")
                break
            if player.status == "ad" and time.time() > end - 30:
                result = (True, "connected (an ad was showing)")
                break
            if player.status == "failed":
                break
            time.sleep(1)
        end = 0
        time.sleep(1.5)
        self.app.alarm._close_window()
        add("YouTube", result is not None, result[1] if result else
            f"did not start ({player._last_err or 'no reason given'}); the local song will play instead")


def start_check(app):
    threading.Thread(target=app.alarm_check.run, daemon=True, name="alarm-check").start()
