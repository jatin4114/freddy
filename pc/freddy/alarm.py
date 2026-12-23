"""The morning alarm: the alarm speaker first, YouTube playlist in a small browser window, phone as backup.

Timeline of a morning (alarm at T):
  T - connect_before_min    connect the Bluetooth alarm speaker (switching Bluetooth on if needed)
  T - youtube_preload_min   open YouTube muted and held: it loads, sits through ads, waits paused at 0:00
  T                         unmute + play (about a second), Windows volume rises, wake light rises warm 20 -> 100 %
  T + ~10 s                 only if YouTube is still not playing does the alarm page play a local song
"""
import json
import logging
import secrets
import subprocess
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import psutil

from . import audio_devices as audio
from . import youtube
from .config import DATA

log = logging.getLogger("freddy.alarm")
BROWSER_PROFILE = DATA / "alarm-chrome"     # the alarm's own Chrome profile; sign in to YouTube here once
BROWSERS = [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"]
# Chrome treats a window as hidden when it is covered, off-screen, or the PC is locked with the screen off, and YouTube
# will not start in a hidden page. That is how the 15 Dec alarm failed. These flags keep the page "visible".
CHROME_FLAGS = ["--autoplay-policy=no-user-gesture-required", "--no-first-run", "--no-default-browser-check",
                "--disable-features=Translate,CalculateNativeWinOcclusion", "--disable-backgrounding-occluded-windows",
                "--disable-renderer-backgrounding", "--disable-background-timer-throttling"]


class Alarm:
    def __init__(self, app):
        self.app = app
        self.state = "idle"            # idle, ringing, stopped, snoozed
        self.started_at = None
        self.stopped_at = None
        self.snooze_until = None
        self.token = None
        self.test = False
        self.speaker_used = None
        self.brief = None
        self.song = None
        self.alarm_date = None         # the day of the real (not test) alarm, shared with the phone app
        self._prev_default = None
        self._lock = threading.Lock()
        self._prepare_running = False
        self.yt = None                 # the YouTube player for the ringing alarm
        self._armed = None             # {"token", "at"} while YouTube is preloaded and waiting for the alarm
        self._preload_for = None       # the alarm time the last preload was for (one attempt each)
        self.preloaded = False         # this ring started from a preloaded YouTube
        self.rehearsal_at = None       # a one-off real alarm (dashboard: Rehearse), run by the normal scheduler
        self._yt_ids = ([], 0.0)       # playlist video ids and when they were fetched

    # ---- before the alarm: get a Bluetooth alarm speaker connected -----------------------
    def prepare(self, until: datetime):
        if self._prepare_running:
            return
        self._prepare_running = True
        name = self.app.cfg["alarm_speaker"]
        try:
            while datetime.now() < until:        # keep trying until the alarm; it tries once more when it rings
                st = audio.speaker_status(name)
                if st["connected"] or not st["found"]:
                    log.info("speaker check before alarm: %s", st)
                    return
                if audio.connect_speaker(name, wait=15):      # switches Bluetooth on first if it is off
                    log.info("%s connected ahead of the alarm", name)
                    self.app.db.log("speaker", f"{name} connected before alarm")
                    return
                time.sleep(60)
        finally:
            self._prepare_running = False

    # ---- before the alarm: YouTube loads silently, so the song starts the moment the alarm rings ----------
    def preload(self, at: datetime):
        if not self.app.cfg.get("youtube_playlist") or self._preload_for == at:
            return False
        with self._lock:
            if self.state == "ringing" or self._armed:
                return False
            self._preload_for = at
            token = secrets.token_hex(8)
            self._armed = {"token": token, "at": at}
        self._select_speaker(self.app.cfg["alarm_speaker"])   # Chrome then opens straight onto the right speaker
        if not self._launch_youtube(token, hold=True):
            self._armed = None
            return False
        log.info("YouTube preloading for the %s alarm", at.strftime("%H:%M"))
        return True

    def disarm(self, why):
        """Close a preloaded YouTube that no alarm took over (alarm turned off or moved)."""
        with self._lock:
            if not self._armed or self.state == "ringing":
                return
            self._armed = None
        log.info("preloaded YouTube closed: %s", why)
        self.yt = None
        self._close_window()
        self._restore_default()

    def busy(self):
        """Ringing, snoozed, preloaded, or a rehearsal coming: nothing else may touch the alarm's Chrome profile."""
        return self.state in ("ringing", "snoozed") or bool(self._armed) or bool(self.rehearsal_at)

    def _yt_alive(self, token):
        a = self._armed
        return (self.state == "ringing" and self.token == token) or bool(a and a["token"] == token)

    def test_ring(self):
        """A test ring that takes the real morning path: preload, wait until YouTube is ready (max 40 s), ring."""
        self._preload_for = None
        if self.preload(datetime.now()):
            for _ in range(40):
                if self.yt and self.yt.status in ("ready", "failed"):
                    break
                time.sleep(1)
        self.fire(test=True)

    # ---- ringing -------------------------------------------------------------
    def desk_mode(self):
        """True when only the camera may stop the alarm, and the camera can actually do it right now."""
        p = self.app.presence
        return (self.app.cfg.get("alarm_stop_mode") == "desk" and not self.test and p.matcher.enrolled
                and not self.app.cfg["camera_paused"] and not str(p.status).startswith("camera busy"))

    def fire(self, test=False, again=False):
        with self._lock:
            if self.state == "ringing":
                return
            self.state, self.test = "ringing", test
            self.started_at, self.stopped_at, self.snooze_until = time.time(), None, None
            a = self._armed                    # take over the preloaded YouTube, if there is one
            self.token = a["token"] if a else secrets.token_hex(8)
            self.brief, self.song = None, None
        cfg, db = self.app.cfg, self.app.db
        db.log("alarm", ("test ring" if test else "ringing") + (" (YouTube preloaded)" if a else ""))
        if self.app.lights.macs:
            def lights_up():
                if test:                       # remember them, so a test ring puts the lights back afterwards
                    self._lights_before = {s["mac"]: s.get("pilot") for s in self.app.lights.status() if s.get("ok")}
                lo, hi = float(cfg.get("wake_light_from", 20)), float(cfg.get("wake_light_to", 100))
                temp = int(cfg.get("wake_light_temp", 2700))
                if again:                      # after a snooze the room is already lit
                    self.app.lights.set(True, hi, temp)
                else:
                    self.app.lights.wake(float(cfg.get("wake_light_min", 1)) * 60, lo, hi, temp)
            threading.Thread(target=lights_up, daemon=True).start()
        self._route_to_speaker(cfg["alarm_speaker"])
        self._open_window()
        if not test:
            self.alarm_date = datetime.now().date().isoformat()
            self.app.cloud.alarm_event(self.alarm_date, state="ringing", rang_at=datetime.now(), snooze_until=None,
                                       stopped_at=None, stopped_by=None, request=None)
            self._save()
            n = self.app.ntfy
            n.send(self.app.t("Alarm baj raha hai! Stop or snooze from here.", "Your alarm is ringing! Stop or snooze it here."), title=f"{cfg['name']}: good morning",
                   priority=4, tags=["alarm_clock"],
                   actions=[n.button("Stop", "stop"), n.button(f"Snooze {cfg['snooze_min']} min", "snooze")])
            threading.Thread(target=self._prepare_brief, daemon=True).start()
            threading.Thread(target=self._watch, daemon=True).start()
        else:
            token = self.token
            threading.Timer(45, lambda: self.token == token and self.stop("test end")).start()

    def _route_to_speaker(self, name):
        """Play on the main speaker (connecting it if needed), else the fallback speaker, then start the volume ramp."""
        dev, main = self._select_speaker(name)
        self.app.db.log("speaker", self.speaker_used)
        self._ramp_volume(dev["id"] if dev else None, main)

    def _select_speaker(self, name):
        """Make the alarm speaker (or the fallback) the Windows default. Safe to call twice: the preload does it first,
        the ring checks again. The first call remembers the old default, which _restore_default puts back."""
        if self._prev_default is None:
            self._prev_default = audio.get_default_output()
        dev, main = None, False
        try:
            dev = audio.connect_speaker(name, wait=12)
            main = bool(dev)
            if not dev:
                dev = audio.find_speaker(self.app.cfg.get("fallback_speaker"))
                dev = dev if dev and dev["state"] == audio.DEVICE_STATE_ACTIVE else None
                log.info("%s not available; playing on %s", name, dev["name"] if dev else "the default speaker")
            if dev:
                audio.set_default_output(dev["id"])
                self.speaker_used = dev["name"]
            else:
                cur = audio.get_default_output()
                self.speaker_used = cur["name"] if cur else "default speaker"
        except Exception as e:
            log.warning("speaker routing failed: %s", e)
            self.speaker_used = "default speaker"
        return dev, main

    def _ramp_volume(self, device_id, main):
        """Windows volume climbs from low to high while it rings (8-20 % on the main speaker, 10-100 % elsewhere);
        _restore_default puts the old level back."""
        cfg = self.app.cfg
        lo, hi = (cfg.get("alarm_volume_speaker") or [8, 20]) if main else (cfg.get("alarm_volume_other") or [10, 100])
        lo, hi = float(lo), float(hi)
        ramp = max(0.1, float(cfg.get("alarm_ramp_min") or 3)) * 60
        try:
            level, muted = audio.get_volume(device_id)
            self._prev_volume = (device_id, level, muted)
            audio.set_volume(device_id, lo, mute=False)
            log.info("Windows volume %d%%%s -> ramp %g-%g%% over %g min on %s", level, " (muted)" if muted else "",
                     lo, hi, ramp / 60, self.speaker_used)
        except Exception as e:
            log.warning("could not set the alarm volume: %s", e)
            return
        token, start = self.token, time.time()

        def climb():
            while self.state == "ringing" and self.token == token:
                frac = min(1.0, (time.time() - start) / ramp)
                try:
                    audio.set_volume(device_id, lo + (hi - lo) * frac)
                except Exception as e:
                    log.warning("volume ramp stopped: %s", e)
                    return
                if frac >= 1:
                    return
                time.sleep(2)
        threading.Thread(target=climb, daemon=True, name="volume-ramp").start()

    def _playlist_ids(self, list_id):
        ids, at = self._yt_ids
        if ids and time.time() - at < 12 * 3600:
            return ids
        try:
            fresh = youtube.playlist_ids(list_id)
            if fresh:
                self._yt_ids = (fresh, time.time())
                return fresh
        except Exception as e:
            log.warning("could not read the playlist: %s", e)
        return ids

    def _browser(self):
        exe = next((b for b in BROWSERS if Path(b).exists()), None)
        if not exe:
            log.error("no Chrome or Edge found for the alarm window")
        return exe

    def _page_cmd(self, exe):
        url = f"http://127.0.0.1:{self.app.cfg['port']}/alarm?t={self.token}"
        return [exe, f"--app={url}", "--window-size=560,520", "--window-position=700,60",
                f"--user-data-dir={BROWSER_PROFILE}", *CHROME_FLAGS]

    def _launch_youtube(self, token, hold):
        """Open the playlist on youtube.com in its own window (music videos refuse to play embedded, error 150) and
        start a Player that steers it through DevTools."""
        exe, list_id = self._browser(), self.app.cfg.get("youtube_playlist")
        if not exe or not list_id:
            return False
        BROWSER_PROFILE.mkdir(parents=True, exist_ok=True)
        self._close_window()                   # a leftover window would keep the DevTools port from opening
        vid = youtube.pick(self._playlist_ids(list_id), self.app.db.recent_song_refs(14))

        def launch():
            port = youtube.free_port()
            subprocess.Popen([exe, f"--app={youtube.watch_url(list_id, vid)}", f"--remote-debugging-port={port}",
                              "--window-size=640,460", "--window-position=40,60",
                              f"--user-data-dir={BROWSER_PROFILE}", *CHROME_FLAGS])
            return port

        def relaunch():                        # Chrome passed the launch to an instance without the DevTools port
            self._close_window()
            port = launch()
            if self.state == "ringing":
                time.sleep(1.5)
                subprocess.Popen(self._page_cmd(exe))
            return port

        def on_song(ref, title):
            self.app.db.song_played("youtube", ref, title)
            self.song = title

        self.yt = youtube.Player(launch(), running=lambda: self._yt_alive(token), volume=lambda: 100,
                                 on_song=on_song, relaunch=relaunch, hold=hold)   # Windows volume does the ramp
        self.yt.start()
        return True

    def _open_window(self):
        exe = self._browser()
        if not exe:
            return
        a, self._armed = self._armed, None
        self.preloaded = bool(a and self.yt and a["token"] == self.token)
        if self.preloaded:
            self.yt.release()                  # unmute and play: the song starts within a second or two
        else:
            self.yt = None
            if self._launch_youtube(self.token, hold=False):
                time.sleep(1.5)                # let YouTube's window open first so the alarm window sits on top
            else:
                self._close_window()
        subprocess.Popen(self._page_cmd(exe))

    def yt_status(self):
        yt = self.yt
        if not yt or not (self.state == "ringing" or self._armed):
            return None                        # the window is closed; its last status no longer means anything
        return {"status": yt.status, "title": yt.title}

    def _close_window(self):
        marker = str(BROWSER_PROFILE).lower()
        killed = []
        for p in psutil.process_iter(["pid", "cmdline"]):
            try:
                if any(marker in (a or "").lower() for a in (p.info["cmdline"] or [])):
                    p.kill()
                    killed.append(p)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        if killed:                             # a dying Chrome would swallow the next launch and its DevTools port
            psutil.wait_procs(killed, timeout=5)

    def _watch(self):
        """Backup ring on the phone, optional stop-by-camera, and a hard stop after max ring time."""
        cfg = self.app.cfg
        backup_sent = False
        token = self.token
        while self.state == "ringing" and self.token == token:
            elapsed = time.time() - self.started_at
            if not backup_sent and elapsed >= float(cfg["backup_after_min"]) * 60:
                n = self.app.ntfy
                n.send(self.app.t(f"Uth jao {cfg['user_name']}! Alarm {int(elapsed // 60)} minute se baj raha hai.",
                                  f"Wake up {cfg['user_name']}! Your alarm has been ringing for {int(elapsed // 60)} minutes."),
                       title=f"{cfg['name']}: WAKE UP", priority=5, tags=["rotating_light"],
                       actions=[n.button("Stop", "stop"), n.button("Snooze", "snooze")])
                backup_sent = True
                self.app.db.log("alarm", "backup sent to phone")
            p = self.app.presence
            if self.desk_mode() and p.last_seen_close and p.last_seen_close > self.started_at:
                log.info("you are up at the desk (face %.0f%% of the frame): stopping", (p.last_face_frac or 0) * 100)
                self.stop("camera")
                return
            if cfg["stop_alarm_when_seen"] and p.last_seen and p.last_seen > self.started_at:
                self.stop("camera")
                return
            if elapsed >= float(cfg["alarm_max_ring_min"]) * 60:
                self.stop("timeout")
                return
            time.sleep(2)

    def _prepare_brief(self):
        try:
            self.brief = self.app.morning_brief_line()
        except Exception as e:
            log.warning("brief failed: %s", e)

    # ---- stopping ----------------------------------------------------------
    def stop(self, source="web"):
        if self.state == "snoozed":            # Stop during a snooze cancels the next ring, except in desk mode
            if source not in ("camera", "timeout", "test end", "override") and self.desk_mode():
                log.info("stop from %s while snoozed refused: desk mode", source)
                self.app.db.log("alarm", f"stop from {source} while snoozed refused (get up to your desk)")
                return "desk"
            return self.cancel_snooze(source)
        with self._lock:
            if self.state != "ringing":
                return False
            if source not in ("camera", "timeout", "test end", "override") and self.desk_mode():
                log.info("stop from %s refused: desk mode, waiting for the camera", source)
                self.app.db.log("alarm", f"stop from {source} refused (get up to your desk)")
                return "desk"
            self.state, self.stopped_at = "stopped", time.time()
        self.app.db.log("alarm", f"stopped from {source}")
        if not self.test and self.alarm_date:
            self.app.cloud.alarm_event(self.alarm_date, state="timeout" if source == "timeout" else "stopped",
                                       stopped_at=datetime.now(), stopped_by=source, request=None)
            self._save()
        time.sleep(1.5)                        # let the page fade out
        self._close_window()
        threading.Thread(target=self._after_stop, args=(source,), daemon=True).start()
        return True

    def _after_stop(self, source):
        try:
            if not self.test and source != "timeout":
                for _ in range(20):            # the brief is written while the alarm rings
                    if self.brief:
                        break
                    time.sleep(1)
                if self.brief:
                    self.app.voice.speak(self.brief["say"])
                    self.app.ntfy.send(self.brief["text"], title=f"{self.app.cfg['name']}: good morning", priority=2)
                    self.app.cloud.say(self.brief["text"])
        finally:
            self._restore_default()
            before, self._lights_before = getattr(self, "_lights_before", None), None
            if self.test and before:
                self.app.lights.restore(before)
            off = float(self.app.cfg.get("lights_off_after_min") or 0)
            if off and self.app.lights.macs:
                threading.Timer(off * 60, lambda: self.state != "ringing" and self.app.lights.set(False)).start()

    def snooze(self, source="web"):
        with self._lock:
            if self.state != "ringing":
                return False
            self.state = "snoozed"
            self.snooze_until = time.time() + float(self.app.cfg["snooze_min"]) * 60
        self.app.db.log("alarm", f"snoozed from {source}")
        if not self.test and self.alarm_date:
            self.app.cloud.alarm_event(self.alarm_date, state="snoozed",
                                       snooze_until=datetime.fromtimestamp(self.snooze_until), request=None)
            self._save()
        time.sleep(1.5)
        self._close_window()
        self._restore_default()
        return True

    def cancel_snooze(self, source):
        """Stopped while snoozed: do not ring again. Use stop(), which applies the desk-mode rule first."""
        with self._lock:
            if self.state != "snoozed":
                return False
            self.state, self.stopped_at, self.snooze_until = "stopped", time.time(), None
        self.app.db.log("alarm", f"stopped from {source} while snoozed")
        self.disarm("snooze cancelled")
        if self.alarm_date and not self.test:
            self.app.cloud.alarm_event(self.alarm_date, state="stopped", stopped_at=datetime.now(),
                                       stopped_by=source, request=None)
            self._save()
        return True

    # ---- surviving a restart ------------------------------------------------
    def _save(self):
        """Remember a real ring or snooze in SQLite, so a crash and restart does not silence it for the day."""
        live = self.state in ("ringing", "snoozed") and not self.test and self.alarm_date
        self.app.db.set("alarm_live", json.dumps({"date": self.alarm_date, "state": self.state, "started": self.started_at,
                                                  "snooze_until": self.snooze_until}) if live else "")

    def resume(self):
        """At start: if Freddy stopped (crash, restart) while today's alarm was ringing or snoozed, carry on."""
        try:
            live = json.loads(self.app.db.get("alarm_live") or "null")
        except ValueError:
            live = None
        if not live or live.get("date") != datetime.now().date().isoformat() or self.state in ("ringing", "snoozed"):
            return
        limit = float(self.app.cfg["alarm_max_ring_min"]) * 60 + 3 * 3600      # rings, snoozes, then give up
        if time.time() - float(live.get("started") or 0) > limit:
            self.app.db.set("alarm_live", "")
            return
        try:                                    # stopped on the phone while Freddy was down: leave it stopped
            row = (self.app.cloud.rest("GET", "alarm_events", {"alarm_date": f"eq.{live['date']}"}) or [None])[0] \
                if self.app.cloud.enabled else None
        except Exception as e:
            log.info("could not read today's alarm from Supabase: %s", e)
            row = None
        if row and (row.get("phone_stopped_at") or row.get("request") == "stop"
                    or row.get("state") in ("stopped", "timeout")):
            self.app.db.set("alarm_live", "")
            self.app.db.log("alarm", "restarted after the alarm was stopped on the phone: not ringing again")
            return
        self.alarm_date = live["date"]
        until = live.get("snooze_until")
        if live.get("state") == "snoozed" and until and until > time.time():
            with self._lock:
                self.state, self.test, self.snooze_until = "snoozed", False, float(until)
                self.started_at = float(live.get("started") or time.time())
            self.app.db.log("alarm", "restarted during a snooze: will ring again at "
                            f"{datetime.fromtimestamp(until):%H:%M}")
            return
        self.app.db.log("alarm", "restarted while the alarm was ringing: ringing again")
        threading.Thread(target=self.fire, kwargs={"again": True}, daemon=True).start()

    def rehearse(self, minutes):
        """A real alarm (desk-only stop, phone pushes, morning brief) in `minutes`, leaving the daily alarm alone."""
        self.rehearsal_at = datetime.now().replace(microsecond=0) + timedelta(minutes=float(minutes))
        self.app.db.log("alarm", f"rehearsal set for {self.rehearsal_at:%H:%M:%S}")
        return self.rehearsal_at

    def check_snooze(self):
        """Every tick: a rehearsal, ringing again after a snooze (preloading YouTube 90 s before), stale preloads."""
        r = self.rehearsal_at
        if r and self.state not in ("ringing", "snoozed"):
            now = datetime.now()
            pre = float(self.app.cfg.get("youtube_preload_min") or 0)
            if now >= r:
                self.rehearsal_at = None
                threading.Thread(target=self.fire, daemon=True).start()
                return
            if pre and now >= r - timedelta(minutes=pre) and not self._armed and self._preload_for != r:
                threading.Thread(target=self.preload, args=(r,), daemon=True).start()
        if self.state == "snoozed" and self.snooze_until:
            left = self.snooze_until - time.time()
            if left <= 0:
                self.state = "idle"
                self.fire(again=True)
                return
            if left <= 90 and not self._armed:
                threading.Thread(target=self.preload, args=(datetime.fromtimestamp(self.snooze_until),),
                                 daemon=True).start()
        a = self._armed
        if a and self.state != "ringing" and datetime.now() > a["at"] + timedelta(minutes=5):
            self.disarm("no alarm took it over")

    def _restore_default(self):
        threading.Thread(target=audio.restore_bt, daemon=True).start()   # Bluetooth off again if Freddy switched it on
        pv, self._prev_volume = getattr(self, "_prev_volume", None), None
        if pv:
            try:
                audio.set_volume(pv[0], pv[1], mute=pv[2])
            except Exception as e:
                log.warning("could not restore the volume: %s", e)
        prev = self._prev_default
        self._prev_default = None
        if prev and self.speaker_used and prev["name"] != self.speaker_used:
            try:
                audio.set_default_output(prev["id"])
            except Exception as e:
                log.warning("could not restore default speaker: %s", e)

    # ---- for the page --------------------------------------------------------
    def pick(self, ids):
        import random
        recent = self.app.db.recent_song_refs(14)
        fresh = [i for i, v in enumerate(ids) if v not in recent]
        return random.choice(fresh or list(range(len(ids)))) if ids else 0

    def info(self):
        cfg = self.app.cfg
        songs = sorted(p.name for p in Path(cfg["songs_dir"]).glob("*") if p.suffix.lower() in (".mp3", ".m4a", ".wav", ".ogg"))
        fallback = "/chime.wav"
        if songs:
            recent = self.app.db.recent_song_refs(14)
            fresh = [s for s in songs if s not in recent] or songs
            import random
            fallback = "/songs/" + random.choice(fresh)
        return {"state": self.state, "playlist": cfg["youtube_playlist"], "fallback": fallback,
                "speaker": self.speaker_used, "test": self.test, "name": cfg["name"],
                "snooze_min": cfg["snooze_min"], "language": cfg.get("language", "hinglish"),
                "youtube": bool(cfg["youtube_playlist"]), "desk_mode": self.desk_mode(),
                "preloaded": self.preloaded, "grace": 10 if self.preloaded else 30}
