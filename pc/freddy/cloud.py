"""Sync with Supabase: alarm settings and events, reminders, the phone app's chat, sleep and check-ins.

The PC uses the project's secret key from data/supabase.key (never committed, never sent anywhere but Supabase).
The phone app signs in as you and only sees rows because you are listed in the `owners` table.
Everything here is best effort: when the network or Supabase is down, Freddy carries on from SQLite.
"""
import json
import logging
import threading
import time
import uuid
from datetime import datetime, timedelta

import requests

from .config import DATA
from .realtime import Realtime
from .remote import token as remote_token
from .settings_schema import SCHEMA

log = logging.getLogger("freddy.cloud")
KEY_FILE = DATA / "supabase.key"
ALARM_KEYS = ("alarm_enabled", "alarm_time", "alarm_days", "backup_after_min", "snooze_min")
LIVE_TABLES = ("commands", "messages", "alarm_events", "alarm_settings", "reminders")
# What the phone may ask the PC to do through the `commands` table: the same calls the dashboard makes.
COMMANDS = {"remind", "settings", "alarm/test", "alarm/stop", "alarm/snooze", "speaker/connect", "alarm/check",
            "lights/all", "lights/control", "lights/name", "lights/alarm", "test/greet", "test/goodnight", "say", "sleep", "wakeup",
            "voice", "camera/cloud", "remote/rotate", "alarm/skip", "quiet"}


def to_utc(dt: datetime) -> str:
    """Local naive datetime -> ISO with offset, which Postgres stores as timestamptz."""
    return dt.astimezone().isoformat(timespec="seconds")


def to_local(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone().replace(tzinfo=None, microsecond=0)


class Cloud:
    def __init__(self, app):
        self.app = app
        self.url = app.cfg.get("supabase_url", "").rstrip("/")
        self.connected = False
        self.last_error = None
        self.phone_seen = None          # datetime of the phone app's last check-in
        self._key = None
        self._key_mtime = None
        self._wake = threading.Event()
        self._dirty = set()
        self._state_sent = (0, None)
        self._lights = (0, [])
        self.rt = Realtime(self.url, lambda: self.key, LIVE_TABLES, self._on_change,
                           on_connect=lambda: (self._dirty.update(LIVE_TABLES), self._wake.set()))

    # ---- plumbing ------------------------------------------------------------
    @property
    def key(self):
        try:
            mtime = KEY_FILE.stat().st_mtime
        except OSError:
            return None
        if mtime != self._key_mtime:
            self._key_mtime = mtime
            self._key = KEY_FILE.read_text(encoding="utf-8").strip() or None
        return self._key

    @property
    def enabled(self):
        return bool(self.url and self.key)

    def _req(self, method, path, params=None, json=None, prefer=None, timeout=10):
        headers = {"apikey": self.key, "Authorization": f"Bearer {self.key}", "Content-Type": "application/json"}
        if prefer:
            headers["Prefer"] = prefer
        r = requests.request(method, f"{self.url}{path}", params=params, json=json, headers=headers, timeout=timeout)
        if r.status_code >= 400:
            raise RuntimeError(f"{method} {path}: {r.status_code} {r.text[:200]}")
        return r.json() if r.content else None

    def rest(self, method, table, params=None, json=None, prefer=None):
        return self._req(method, f"/rest/v1/{table}", params, json, prefer)

    def _bg(self, fn, *args, **kw):
        """Fire-and-forget write, so a slow network never delays the alarm."""
        if not self.enabled:
            return

        def run():
            try:
                fn(*args, **kw)
            except Exception as e:
                log.warning("cloud write failed: %s", e)
        threading.Thread(target=run, daemon=True).start()

    # ---- main loop -----------------------------------------------------------
    def start(self):
        threading.Thread(target=self._loop, daemon=True, name="cloud").start()

    def _on_change(self, table, kind, rec):
        """A row changed in Supabase (over the websocket). Wake the loop only for changes made by the phone."""
        if table == "messages" and (kind != "INSERT" or rec.get("sender") != "me"):
            return
        if table == "commands" and kind != "INSERT":
            return
        if table == "alarm_events" and not rec.get("request"):
            return
        if table == "alarm_settings" and rec.get("updated_by") == "pc":
            return
        self._dirty.add(table)
        self._wake.set()

    def kick(self):
        """Something changed on the PC: push it now rather than at the next tick."""
        self._wake.set()

    def _loop(self):
        n, last_slow = 0, 0.0
        while True:
            ringing = self.app.alarm.state == "ringing"
            self._wake.wait(3 if ringing else 5)
            self._wake.clear()
            dirty, self._dirty = self._dirty, set()
            if not self.enabled:
                continue
            self.rt.start()
            live = self.rt.connected
            slow = time.time() - last_slow >= 30           # safety net, and PC-side changes
            try:
                if "commands" in dirty or slow or not live:
                    self.pull_commands()
                if "messages" in dirty or slow or not live:
                    self.pull_messages()
                if "alarm_events" in dirty or slow or (not live and (ringing or n % 2 == 0)):
                    self.check_alarm_request()
                if "alarm_settings" in dirty or slow or repr(self._settings_row()) != self.app.db.get("cloud_settings_pushed"):
                    self.sync_settings()
                if "reminders" in dirty or slow or self.app.db.dirty_reminders():
                    self.sync_reminders()
                if slow:
                    self.check_devices()
                    last_slow = time.time()
                self.push_state()
                self.connected, self.last_error = True, None
            except Exception as e:
                if self.connected or self.last_error != str(e):
                    log.warning("cloud sync failed: %s", e)
                self.connected, self.last_error = False, str(e)
            n += 1

    # ---- commands from the phone ---------------------------------------------
    def pull_commands(self):
        rows = self.rest("GET", "commands", {"handled_at": "is.null", "order": "id", "limit": "20"})
        for c in rows or []:
            self.rest("PATCH", "commands", {"id": f"eq.{c['id']}"}, {"handled_at": to_utc(datetime.now())})
            age = (datetime.now() - to_local(c["created_at"])).total_seconds()
            if age > 120:
                self._bg(self.rest, "PATCH", "commands", {"id": f"eq.{c['id']}"}, {"result": {"ok": False, "error": "too old"}})
                continue
            threading.Thread(target=self._run_command, args=(c,), daemon=True).start()

    def _run_command(self, c):
        kind, args = c["kind"], c.get("args") or {}
        log.info("phone command: %s %s", kind, args)
        try:
            if kind not in COMMANDS:
                result = {"ok": False, "error": f"unknown command {kind}"}
            elif kind == "say":
                self.app.voice.speak(str(args.get("text", ""))[:500])
                result = {"ok": True}
            else:
                result = self.app.api(f"/api/{kind}", {**args, "source": "phone app"})
            if kind.startswith("lights/"):
                self._lights = (0, [])                     # read the bulbs again for pc_state
        except Exception as e:
            log.exception("phone command failed")
            result = {"ok": False, "error": str(e)}
        try:
            self.rest("PATCH", "commands", {"id": f"eq.{c['id']}"}, {"result": json.loads(json.dumps(result, default=str))})
        except Exception as e:
            log.warning("could not send the command result: %s", e)
        if kind == "camera/cloud":                          # renewed every ~45 s while watching: keep the table small
            threading.Timer(30, lambda: self._bg(self.rest, "DELETE", "commands", {"id": f"eq.{c['id']}"})).start()
        self.kick()

    # ---- the PC's live status for the phone ----------------------------------
    def _light_rows(self):
        t, rows = self._lights
        if time.time() - t > 60:
            names = self.app.cfg.get("light_names") or {}
            try:
                rows = [{"mac": b["mac"], "name": names.get(b["mac"]) or b.get("label") or b.get("ip") or b["mac"],
                         "kind": b.get("kind"), "ok": b.get("ok"), "on": b.get("on"), "dimming": b.get("dimming"),
                         "temp": b.get("temp"), "color": b.get("color"), "alarm": b.get("alarm")}
                        for b in self.app.lights.all(False)]
            except Exception as e:
                log.info("lights for pc_state: %s", e)
            self._lights = (time.time(), rows)
        return rows

    def pc_state(self):
        s = self.app.state()
        a, p = s["alarm"], s["presence"]
        return {"present": p["present"], "status": p["status"], "last_seen": p["last_seen"], "quiet": p["quiet"],
                "alarm": {"enabled": a["enabled"], "time": a["time"], "next": a["next"], "state": a["state"],
                          "song": getattr(self.app.alarm, "song", None)},
                "speaker": {"name": a["speaker"].get("name"), "connected": a["speaker"].get("connected"),
                            "state": a["speaker"].get("state")},
                "lights": self._light_rows(), "weather": s["extras"]["weather"], "place": s["extras"]["place"],
                "desk_today_min": s["desk"]["today_min"], "bedtime": s["bedtime"],
                "sleep": {"active": s["sleep"]["active"], "since": s["sleep"]["since"] if s["sleep"]["active"] else None,
                          "settings": s["sleep"]["settings"]},
                "listening": s["listen"]["on"], "brain": s["brain"]["model"],
                "camera_paused": s["presence"]["camera_paused"],
                "remote": {**{k: s["remote"][k] for k in ("camera", "cloud", "cloud_fps", "lan", "status")},
                           "token": remote_token(), "watching": len(s["remote"]["watching"])},
                "settings": s["settings"], "settings_schema": SCHEMA, "skip": s["skip"], "quiet_until": s["quiet_until"],
                "check": s["alarm_check"] and {"at": s["alarm_check"].get("at"),
                                               "ok": all(i["ok"] for i in s["alarm_check"]["items"])}}

    def push_state(self):
        """Upsert the pc_state row when something the phone shows has changed, and at least once a minute."""
        state = self.pc_state()
        blob = json.dumps(state, sort_keys=True, default=str)
        t, last = self._state_sent
        if blob == last and time.time() - t < 60:
            return
        self.rest("POST", "pc_state", params={"on_conflict": "id"}, prefer="resolution=merge-duplicates",
                  json={"id": 1, "state": json.loads(blob), "updated_at": to_utc(datetime.now())})
        self._state_sent = (time.time(), blob)

    # ---- alarm ---------------------------------------------------------------
    def _settings_row(self):
        c = self.app.cfg
        return {"enabled": bool(c["alarm_enabled"]), "alarm_time": c["alarm_time"], "days": list(c["alarm_days"]),
                "backup_after_min": int(float(c["backup_after_min"])), "snooze_min": int(float(c["snooze_min"])),
                "skip_date": c.get("alarm_skip_date") or None}

    def sync_settings(self):
        db = self.app.db
        row = (self.rest("GET", "alarm_settings", {"id": "eq.1"}) or [None])[0]
        if row and row["updated_by"] != "pc" and row["updated_at"] != db.get("cloud_settings_seen"):
            changes = {"alarm_enabled": row["enabled"], "alarm_time": row["alarm_time"], "alarm_days": row["days"],
                       "backup_after_min": row["backup_after_min"], "snooze_min": row["snooze_min"],
                       "alarm_skip_date": row.get("skip_date") or ""}
            self.app.cfg.update(changes)
            db.set("cloud_settings_pushed", repr(self._settings_row()))
            db.set("cloud_settings_seen", row["updated_at"])
            db.log("alarm", f"settings changed on the phone: {row['alarm_time']}, {'on' if row['enabled'] else 'off'}")
            log.info("alarm settings from phone: %s", changes)
            return
        mine = self._settings_row()
        if repr(mine) != db.get("cloud_settings_pushed") or not row:
            res = self.rest("POST", "alarm_settings", params={"on_conflict": "id"},
                            json={"id": 1, **mine, "updated_by": "pc"},
                            prefer="resolution=merge-duplicates,return=representation")
            db.set("cloud_settings_pushed", repr(mine))
            if res:
                db.set("cloud_settings_seen", res[0]["updated_at"])

    def alarm_event(self, alarm_date, **fields):
        """Record the PC alarm's state for the day; the phone reads it before its backup ring."""
        row = {"alarm_date": alarm_date, **{k: (to_utc(v) if isinstance(v, datetime) else v) for k, v in fields.items()}}
        self._bg(self.rest, "POST", "alarm_events", params={"on_conflict": "alarm_date"}, json=row,
                 prefer="resolution=merge-duplicates")

    def check_alarm_request(self):
        """The phone app asked to stop or snooze the PC alarm."""
        alarm = self.app.alarm
        if alarm.state not in ("ringing", "snoozed") or alarm.test or not alarm.alarm_date:
            return
        row = (self.rest("GET", "alarm_events", {"alarm_date": f"eq.{alarm.alarm_date}",
                                                 "select": "request,request_at"}) or [None])[0]
        if not row or not row["request"] or not row["request_at"]:
            return
        if to_local(row["request_at"]).timestamp() < alarm.started_at - 5:
            return                                  # an old request from before this ring
        self.rest("PATCH", "alarm_events", {"alarm_date": f"eq.{alarm.alarm_date}"}, {"request": None})
        log.info("phone app asked to %s the alarm", row["request"])
        if row["request"] == "stop":
            if alarm.stop("phone app") == "desk":          # the same rule for ringing and snoozed
                self.say(self.app.desk_text())
        elif alarm.state == "ringing":
            alarm.snooze("phone app")

    # ---- reminders -----------------------------------------------------------
    def sync_reminders(self):
        db = self.app.db
        # 1. push local changes (new reminders and status changes made on the PC)
        for r in db.dirty_reminders():
            if not r["remote_id"]:
                db.set_remote_id(r["id"], str(uuid.uuid4()))
                r = db.reminder(r["id"])
            self.rest("POST", "reminders", params={"on_conflict": "id"}, prefer="resolution=merge-duplicates",
                      json={"id": r["remote_id"], "text": r["text"], "due_at": to_utc(datetime.fromisoformat(r["due_at"])),
                            "status": r["status"], "source": r["source"] or "pc",
                            "created_at": to_utc(datetime.fromisoformat(r["created_at"]))})
            db.clear_dirty(r["id"])
        # 2. pull changes made on the phone
        since = db.get("cloud_rem_since") or "1970-01-01T00:00:00+00:00"
        rows = self.rest("GET", "reminders", {"updated_at": f"gt.{since}", "order": "updated_at", "limit": "200"}) or []
        for row in rows:
            db.upsert_remote_reminder(row["id"], row["text"], to_local(row["due_at"]), row["status"],
                                      row.get("source") or "phone")
            db.set("cloud_rem_since", row["updated_at"])

    # ---- chat from the phone app ---------------------------------------------
    def pull_messages(self):
        rows = self.rest("GET", "messages", {"sender": "eq.me", "handled_at": "is.null", "order": "id", "limit": "10"})
        for m in rows or []:
            self.rest("PATCH", "messages", {"id": f"eq.{m['id']}"}, {"handled_at": to_utc(datetime.now())})
            age = (datetime.now() - to_local(m["created_at"])).total_seconds()
            if age > 15 * 60:
                log.info("ignoring old chat message (%d s): %s", age, m["text"])
                continue
            log.info("from phone app: %s", m["text"])
            threading.Thread(target=self._answer, args=(m["text"],), daemon=True).start()

    def _answer(self, text):
        try:
            reply = self.app.chat(text)
        except Exception as e:
            log.exception("chat failed")
            reply = f"Sorry, something went wrong: {e}"
        if reply:
            self.say(reply)

    def voice_to_chat(self, text, reply):
        """Phone voice requests show in the phone's chat history too (already handled, so not answered twice)."""
        def post():
            self.rest("POST", "messages", json={"sender": "me", "text": "\U0001F3A4 " + text, "handled_at": to_utc(datetime.now())})
            self.rest("POST", "messages", json={"sender": "freddy", "text": reply})
        self._bg(post)

    def say(self, text):
        """Post a message from Freddy into the phone app's chat."""
        self._bg(self.rest, "POST", "messages", json={"sender": "freddy", "text": text})

    # ---- phone check-ins and sleep ------------------------------------------
    def check_devices(self):
        # The PC checks in too: Supabase pushes "PC offline" to the phone when these stop (see README).
        nxt = self.app.next_alarm(datetime.now())
        self.rest("POST", "devices", params={"on_conflict": "name"}, prefer="resolution=merge-duplicates",
                  json={"name": "pc", "last_seen": to_utc(datetime.now()),
                        "info": {"next_alarm": nxt.isoformat(timespec="minutes") if nxt else None}})
        rows = self.rest("GET", "devices", {"select": "name,last_seen", "name": "eq.phone", "limit": "1"}) or []
        self.phone_seen = to_local(rows[0]["last_seen"]) if rows else None

    def phone_active(self):
        """True when the phone app checked in recently, so it rings reminders itself."""
        return bool(self.enabled and self.phone_seen and datetime.now() - self.phone_seen < timedelta(hours=26))

    def last_sleep(self, now):
        """Last night's sleep from the watch, if Samsung Health has synced it by now."""
        if not self.enabled:
            return None
        try:
            rows = self.rest("GET", "sleep_sessions", {"end_at": f"gt.{to_utc(now - timedelta(hours=16))}",
                                                       "order": "end_at.desc", "limit": "1"})
        except Exception as e:
            log.info("no sleep data: %s", e)
            return None
        return rows[0] if rows else None

    def coach_today(self, now):
        """Short summary of today's plan from the Claude coach (scheduled task), cached for 10 minutes."""
        if not self.enabled:
            return None
        day = now.date().isoformat()
        cached = getattr(self, "_coach_cache", None)
        if cached and cached[0] == day and time.time() - cached[1] < 600:
            return cached[2]
        try:
            # Today's plan, or tomorrow's when the coach was run in the evening.
            rows = self.rest("GET", "coach_plans", {"select": "day,summary", "day": f"gte.{day}", "kind": "eq.daily",
                                                    "order": "day.asc", "limit": "1"}) or []
        except Exception as e:
            log.info("no coach plan: %s", e)
            return cached[2] if cached and cached[0] == day else None
        summary = None
        if rows:
            summary = rows[0]["summary"]
            if rows[0]["day"] != day:
                summary = f"(plan for tomorrow, {rows[0]['day']}) {summary}"
        self._coach_cache = (day, time.time(), summary)
        return summary

    # ---- linking the phone ---------------------------------------------------
    def link_phone(self, email):
        """Create your login (once) and return a one-time sign-in code for the phone app. No email is sent."""
        email = email.strip().lower()
        try:
            self._req("POST", "/auth/v1/admin/users", json={"email": email, "email_confirm": True})
        except RuntimeError as e:
            if "already" not in str(e) and "email_exists" not in str(e):
                raise
        link = self._req("POST", "/auth/v1/admin/generate_link", json={"type": "magiclink", "email": email})
        uid = link.get("id") or (link.get("user") or {}).get("id")
        code = link.get("email_otp") or (link.get("properties") or {}).get("email_otp")
        if not uid or not code:
            raise RuntimeError("Supabase did not return a sign-in code")
        self.rest("POST", "owners", params={"on_conflict": "uid"}, json={"uid": uid},
                  prefer="resolution=merge-duplicates")
        self.app.db.log("phone", "sign-in code made for the phone app")
        self.app.remote.rotate()                # a new phone sign-in: the old camera secret stops working
        return {"code": code, "email": email, "expires_min": 60}

    def status(self):
        return {"enabled": self.enabled, "has_key": bool(self.key), "connected": self.connected,
                "error": self.last_error, "url": self.url, "live": self.rt.connected,
                "phone_seen": self.phone_seen.isoformat(timespec="minutes") if self.phone_seen else None,
                "phone_active": self.phone_active()}
