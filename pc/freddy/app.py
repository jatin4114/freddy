"""Freddy's main loop: ties together camera, voice, brain, alarm, reminders, phone and web page."""
import ctypes
import logging
import logging.handlers
import re
import sys
import threading
import time
from datetime import datetime, timedelta

from . import audio_devices as audio
from .alarm import Alarm
from .brain import ACTION_INTENTS, Brain
from .check import AlarmCheck, start_check
from .cloud import Cloud
from .config import DATA, Config
from .db import DB
from .desk import DeskTime
from .info import Info
from .listen import Listener
from .lights import Lights
from .lights import discover as discover_lights
from .notify import Ntfy
from .presence import Presence
from .remote import Remote
from .server import start_server
from .settings_schema import SCHEMA, clean as clean_setting, values as setting_values
from .voice import Voice

log = logging.getLogger("freddy")
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
STOP_WORDS = {"stop", "stop alarm", "band", "band karo", "alarm band karo", "off", "uth gaya", "utha"}
OVERRIDE_WORDS = {"override", "emergency stop", "force stop"}
YES = re.compile(r"^(yes|y|yeah|yep|yup|ok|okay|sure|haan|haa|ha|han|ji|ji haan|haan ji|do it|confirm|kar do|haan kar do)$")
NO = re.compile(r"^(no|n|nope|nah|nahi|na|mat karo|rehne do|leave it|cancel)$")


def hhmm(s):
    h, m = map(int, s.split(":"))
    return h, m


class App:
    def __init__(self):
        self.cfg = Config()
        self.db = DB()
        self.brain = Brain(self.cfg)
        self.voice = Voice(self.cfg)
        self.ntfy = Ntfy(self.cfg, self.db, self.on_phone)
        self.presence = Presence(self.cfg, self.on_arrival)
        self.lights = Lights(self.cfg)
        self.alarm = Alarm(self)
        self.alarm_check = AlarmCheck(self)
        self.desk = DeskTime(self)
        self.info = Info(self)
        self.listener = Listener(self)
        self.cloud = Cloud(self)
        self.remote = Remote(self)
        self.greeting_cache = None
        self._speaker_cache = (0, None)
        self.pending = None             # an action asked back ("Set the alarm to 07:00?"), for 3 minutes

    # ---- time helpers --------------------------------------------------------
    def alarm_on(self, day: datetime):
        """The alarm datetime on that day, or None if the alarm is off that day."""
        if not self.cfg["alarm_enabled"] or DAYS[day.weekday()] not in self.cfg["alarm_days"]:
            return None
        if self.cfg.get("alarm_skip_date") == day.date().isoformat():     # "skip the next alarm"
            return None
        h, m = hhmm(self.cfg["alarm_time"])
        return day.replace(hour=h, minute=m, second=0, microsecond=0)

    def muted(self, now=None):
        """Do not disturb: no greetings, nudges or spoken replies until quiet_until. The alarm still rings."""
        q = self.cfg.get("quiet_until") or ""
        try:
            return bool(q) and (now or datetime.now()) < datetime.fromisoformat(q)
        except ValueError:
            return False

    def skip_next(self, on: bool):
        """Skip (or un-skip) the next alarm only; the days and time stay as they are."""
        now = datetime.now()
        if not on:
            self.cfg.update({"alarm_skip_date": ""})
            return {"ok": True, "skip": None, "next": self._iso(self.next_alarm(now))}
        nxt = self.next_alarm(now)
        if not nxt:
            return {"ok": False, "error": "No alarm coming up to skip."}
        self.cfg.update({"alarm_skip_date": nxt.date().isoformat()})
        self.db.log("alarm", f"skipping {nxt:%a %d %b %H:%M}")
        return {"ok": True, "skip": nxt.date().isoformat(), "next": self._iso(self.next_alarm(now))}

    def set_quiet(self, minutes: float):
        until = datetime.now() + timedelta(minutes=float(minutes)) if float(minutes) > 0 else None
        self.cfg.update({"quiet_until": until.isoformat(timespec="seconds") if until else ""})
        self.db.log("quiet", f"do not disturb until {until:%H:%M}" if until else "do not disturb off")
        return {"ok": True, "until": self.cfg["quiet_until"] or None}

    @staticmethod
    def _iso(dt):
        return dt.isoformat(timespec="minutes") if dt else None

    def next_alarm(self, after: datetime):
        for i in range(8):
            at = self.alarm_on(after + timedelta(days=i))
            if at and at > after:
                return at
        return None

    @staticmethod
    def night_key(now):
        return (now - timedelta(hours=12)).date().isoformat()

    def bedtime_for(self, night: str):
        h, m = hhmm(self.cfg["bedtime"])
        d = datetime.fromisoformat(night).replace(hour=h, minute=m)
        return d + timedelta(days=1) if h < 12 else d

    def t(self, hinglish, english):
        """Pick the reply in the language set on the dashboard."""
        return english if self.cfg.get("language", "hinglish") == "english" else hinglish

    def fmt_when(self, dt: datetime, now=None):
        now = now or datetime.now()
        if dt.date() == now.date():
            return self.t(f"aaj {dt:%H:%M}", f"today at {dt:%H:%M}")
        if dt.date() == (now + timedelta(days=1)).date():
            return self.t(f"kal {dt:%H:%M}", f"tomorrow at {dt:%H:%M}")
        return f"{dt:%a %d %b %H:%M}"

    def reminders_text(self, start, end, limit=3):
        items = self.db.reminders_between(start, end)[:limit]
        return "; ".join(f"{r['text']} at {r['due_at'][11:16]}" for r in items) or None

    def sleep_text(self, now):
        s = self.cloud.last_sleep(now)
        if s:
            start, end = (datetime.fromisoformat(s[k]).astimezone() for k in ("start_at", "end_at"))
            hm = lambda m: f"{m // 60} h {m % 60} min" if m >= 60 else f"{m} min"
            bed = round((end - start).total_seconds() / 60)
            # the same numbers as Samsung Health: actual sleep time, sleep time (in bed), then the stages
            text = f"{hm(s['minutes'])} asleep, {hm(bed)} in bed, {start:%H:%M} to {end:%H:%M} (from the watch)"
            st = s.get("stages") or {}
            parts = [f"{name} {hm(st[key])}" for name, key in (("deep", "deep"), ("REM", "rem"), ("light", "light"),
                                                               ("awake", "awake")) if st.get(key)]
            return text + (": " + ", ".join(parts) if parts else "")
        gn = self.db.get("goodnight_at")
        if not gn:
            return None
        gn = datetime.fromisoformat(gn)
        hours = (now - gn).total_seconds() / 3600
        if not 2 <= hours <= 14:
            return None
        return f"about {int(hours)} h {int((hours % 1) * 60)} min since good night at {gn:%H:%M} (no watch data yet)"

    # ---- greetings -----------------------------------------------------------
    def greeting_line(self, now, away_s):
        bt = self.bedtime_for(self.night_key(now))
        late = bt - timedelta(minutes=60) <= now < bt + timedelta(hours=5) or now.hour < 4   # not the next morning
        first_today = self.db.get("first_seen_date") != now.date().isoformat()
        facts = {"time": f"{now:%H:%M}, {now:%A %d %b}",
                 "reminders in the next 3 hours": self.reminders_text(now, now + timedelta(hours=3))}
        if away_s:
            facts["away for"] = f"{int(away_s // 3600)} h {int(away_s % 3600 // 60)} min"
        if late:
            nxt = self.next_alarm(now)
            facts["bedtime"] = self.cfg["bedtime"]
            facts["next alarm"] = f"{nxt:%H:%M}" if nxt else "off"
            return self.brain.line("It is late at night and Jatin just sat down at his desk. Greet him and gently "
                                   "nudge him to wrap up and sleep soon.", facts, fallback="arrival_late")
        if first_today and now.hour < 12:
            facts["last night"] = self.sleep_text(now)
            todo = " Mention the reminders." if facts["reminders in the next 3 hours"] else ""
            return self.brain.line("Jatin just sat down at his desk for the first time this morning. Greet him." + todo,
                                   facts, fallback="arrival_morning")
        todo = " Mention the reminder that is due soon." if facts["reminders in the next 3 hours"] else ""
        return self.brain.line("Jatin just came back to his desk after being away. Welcome him back." + todo,
                               facts, fallback="arrival")

    def on_arrival(self, away_s):
        now = datetime.now()
        if self.presence.quiet or self.alarm.state == "ringing" or self.muted(now):
            return
        cache, self.greeting_cache = self.greeting_cache, None
        fresh = cache and time.time() - cache["at"] < 20 * 60 and cache["day"] == now.date().isoformat() \
            and cache["first_today"] == (self.db.get("first_seen_date") != now.date().isoformat())
        self.db.set("first_seen_date", now.date().isoformat())
        line = cache["line"] if fresh else self.greeting_line(now, away_s)
        if self.alarm.state == "ringing":       # the alarm started while the line was being written
            return
        ok = self.voice.play(*cache["audio"]) if fresh else self.voice.speak(line["say"])
        self.db.log("greeted", line["text"] if ok else "greeting skipped (busy)")

    def _prepare_loop(self):
        """Write and voice the next greeting while you are away, so it plays the moment you are recognised."""
        while True:
            try:
                now = datetime.now()
                away = None if self.presence.last_seen is None else time.time() - self.presence.last_seen
                soon = away is None or away >= max(0.0, float(self.cfg["greet_after_away_min"]) * 60 - 600)
                stale = (self.greeting_cache is None or time.time() - self.greeting_cache["at"] > 15 * 60
                         or self.greeting_cache["day"] != now.date().isoformat())
                active = self.presence.matcher.enrolled and not self.presence.quiet and not self.cfg["camera_paused"]
                if active and soon and stale and self.alarm.state != "ringing":
                    first_today = self.db.get("first_seen_date") != now.date().isoformat()
                    line = self.greeting_line(now, None)
                    self.greeting_cache = {"line": line, "audio": self.voice.synth(line["say"]), "at": time.time(),
                                           "day": now.date().isoformat(), "first_today": first_today}
                    log.info("greeting ready: %s", line["text"])
            except Exception as e:
                log.warning("could not prepare greeting: %s", e)
            time.sleep(60)

    # ---- night and morning ---------------------------------------------------
    def goodnight(self, source="bedtime"):
        """Sleep mode: does what the sleep_* settings turn on. Bedtime starts it once a night; the Sleep button, the
        phone app and "good night" in chat start it any time. "I'm up" or stopping the alarm ends it. A test only
        says the line."""
        now = datetime.now()
        cfg, test = self.cfg, source == "test"
        night = self.night_key(now)
        if not test:
            self.db.set("goodnight_night", night)
            self.db.set("goodnight_at", now.replace(microsecond=0).isoformat())
            self.presence.quiet = self.night_quiet(now)          # camera off now, not at the next tick
            self.db.log("sleep", f"sleep mode on ({source})")
            mode = cfg.get("sleep_lights", "leave")
            if mode in ("off", "fade"):
                self.lights.sleep(float(cfg.get("sleep_lights_fade_min") or 0) * 60 if mode == "fade" else 0)
            if cfg.get("sleep_mic_off") and cfg.get("voice_commands"):
                cfg.update({"voice_commands": False})
                self.db.set("sleep_mic_restore", "1")
        nxt = self.next_alarm(now)
        facts = {"time": f"{now:%H:%M}",
                 "next alarm": self.fmt_when(nxt, now) if nxt else "alarm is off",
                 "first reminders tomorrow": self.reminders_text(now, (now + timedelta(days=1)).replace(hour=14, minute=0)),
                 "calendar tomorrow": self.info.events_text((now + timedelta(hours=10)).date(), 2),
                 "sleep this week": self.info.sleep_week_text(now)}
        todo = " Mention the first reminder tomorrow." if facts["first reminders tomorrow"] else ""
        line = self.brain.line("It is bedtime. Say good night to Jatin warmly and tell him when the next alarm rings."
                               + todo, facts, fallback="goodnight")
        if cfg.get("sleep_notify_phone", True):
            self.ntfy.send(line["text"], title=f"{cfg['name']}: good night", priority=3, tags=["crescent_moon"])
            self.cloud.say(line["text"])
        if cfg.get("sleep_speaker_ready", True):
            self.night_speaker()
        if cfg.get("sleep_say_goodnight", True):
            self.voice.speak(line["say"])
        audio.restore_bt()                     # Bluetooth off again if Freddy switched it on for this
        self.db.log("goodnight", line["text"])
        if not test and cfg.get("sleep_alarm_check", True) and self.db.get("alarm_check_night") != night \
                and self.next_alarm(now):
            self.db.set("alarm_check_night", night)
            start_check(self)
        return line

    SLEEP_KEYS = ("sleep_say_goodnight", "sleep_notify_phone", "sleep_camera_off", "sleep_speaker_ready",
                  "sleep_alarm_check", "sleep_lights", "sleep_lights_fade_min", "sleep_mic_off")

    def night_speaker(self):
        """Before good night: connect Freddy's speaker if it is off, and make sure the line can be heard (at least
        the start of the alarm ramp: 8 % on the speaker, 10 % on the laptop)."""
        try:
            dev = audio.connect_speaker(self.cfg["alarm_speaker"], wait=12)
            floor = (self.cfg.get("alarm_volume_speaker") or [8])[0] if dev else (self.cfg.get("alarm_volume_other") or [10])[0]
            audio.ensure_audible(dev["id"] if dev else None, floor)
            self._speaker_cache = (0, None)
        except Exception as e:
            log.warning("speaker before good night: %s", e)

    def morning_brief_line(self):
        now = datetime.now()
        end = now.replace(hour=23, minute=59)
        facts = {"time": f"{now:%H:%M}, {now:%A %d %b}", "sleep": self.sleep_text(now),
                 "reminders today": self.reminders_text(now, end, 4) or "none",
                 "weather today": self.info.weather_today(), "calendar today": self.info.events_text(now.date(), 3),
                 "sleep this week": self.info.sleep_week_text(now)}
        return self.brain.line("The morning alarm was just stopped. Give Jatin a short, upbeat morning brief: how "
                               "long he slept, the weather, and what is on today (calendar and reminders). Mention the "
                               "week's sleep only if it was short. Three short sentences at most.", facts,
                               fallback="brief")

    def wake_up(self, source="chat"):
        """You said you are up: end the night's quiet mode and give the morning brief."""
        gn = self.db.get("goodnight_at")
        if gn:
            self.db.set("alarm_stopped_after_gn", gn)        # camera and greetings back on
        self.presence.quiet = False
        line = self.morning_brief_line()
        self.db.log("wakeup", f"{source}: {line['text']}")
        if self.presence.present:
            self.voice.speak(line["say"])
        return line

    def night_quiet(self, now):
        """Camera off and no greetings: sleep mode, unless its camera setting is off."""
        return bool(self.cfg.get("sleep_camera_off", True)) and self.sleep_active(now)

    def sleep_active(self, now):
        """Sleep mode is on: from good night until the alarm is stopped, you say you are up, or 12 hours."""
        gn = self.db.get("goodnight_at")
        if not gn or self.alarm.state == "ringing":
            return False
        gn = datetime.fromisoformat(gn)
        if now - gn > timedelta(hours=12):
            return False
        nxt = self.next_alarm(gn)
        end = nxt if nxt and nxt - gn < timedelta(hours=14) else (gn + timedelta(days=1)).replace(hour=8, minute=0)
        return now < end and not self.db.get("alarm_stopped_after_gn") == gn.isoformat()

    # ---- reminders -----------------------------------------------------------
    def deliver(self, r):
        self.db.set_reminder_status(r["id"], "sent")
        if not self.cloud.phone_active():        # the phone app rings its own reminders
            self.ntfy.send(r["text"], title=f"{self.cfg['name']}: reminder", priority=4, tags=["bell"])
        self.db.log("reminder", r["text"])
        if self.presence.present and not self.presence.quiet and not self.muted():
            line = self.brain.line("Remind Jatin about this task right now, in one short sentence.",
                                   {"task": r["text"]}, fallback="reminder", extra=r["text"])
            self.voice.speak(line["say"])

    # ---- messages from the phone or the web page ---------------------------
    def desk_text(self):
        return self.t("Ye alarm sirf camera band karega: utho aur desk pe aao. Snooze chalega; emergency ho to 'override' likho.",
                      "Only the camera can stop this one: get up and come to your desk. Snooze still works; "
                      "type 'override' in an emergency.")

    def stop_reply(self, result):
        if result == "desk":
            return self.desk_text()
        return (self.t("Alarm band.", "Alarm stopped.") if result
                else self.t("Abhi koi alarm nahi baj raha.", "No alarm is ringing right now."))

    def on_phone(self, text, is_cmd):
        """A Stop or Snooze button on a ntfy notification (notify.py checks its code; typed ntfy messages are ignored)."""
        low = text.lower().strip(" .!")
        if low in STOP_WORDS or low in OVERRIDE_WORDS:
            r = self.alarm.stop("override" if low in OVERRIDE_WORDS else "phone")
            if r == "desk" or (not r and not is_cmd):
                self.ntfy.send(self.stop_reply(r), priority=4 if r == "desk" else 3)
            return
        if low.startswith("snooze"):
            self.alarm.snooze("phone")
            return
        if is_cmd:
            return
        reply = self.handle_text(text)
        self.ntfy.send(reply["text"])
        self.say_if_here(reply)

    def chat(self, text):
        """A message typed in the phone app. Returns Freddy's reply."""
        low = text.lower().strip(" .!")
        if low in STOP_WORDS:
            return self.stop_reply(self.alarm.stop("phone app"))
        if low in OVERRIDE_WORDS:
            return self.stop_reply(self.alarm.stop("override"))
        if low.startswith("snooze"):
            return (self.t("Snooze kiya.", "Snoozed.") if self.alarm.snooze("phone app")
                    else self.t("Abhi koi alarm nahi baj raha.", "No alarm is ringing right now."))
        if low.startswith("log ") or low.startswith("log:"):
            # The message itself stays in Supabase; the Claude coach reads it on its next run.
            self.db.log("coach-log", text)
            return self.t("Noted, coach ko bata dunga.", "Noted for your coach.")
        reply = self.handle_text(text)
        self.say_if_here(reply)
        return reply["text"]

    def phone_voice(self, text):
        """Speech from the phone app's mic (already text, "Freddy" taken off). Returns the reply for the phone."""
        low = text.lower().strip(" .!?,")
        if low in STOP_WORDS or low.startswith("stop"):
            msg = self.stop_reply(self.alarm.stop("phone voice"))
            reply = {"text": msg, "say": msg}
        elif low in OVERRIDE_WORDS:
            msg = self.stop_reply(self.alarm.stop("override"))
            reply = {"text": msg, "say": msg}
        elif low.startswith("snooze"):
            msg = (self.t("Snooze kiya.", "Snoozed.") if self.alarm.snooze("phone voice")
                   else self.t("Abhi koi alarm nahi baj raha.", "No alarm is ringing right now."))
            reply = {"text": msg, "say": msg}
        else:
            reply = self.handle_text(text)
            self.say_if_here(reply)
        self.db.log("voice", f"(phone) {text} -> {reply['text']}")
        return reply

    def say_if_here(self, reply):
        """Phone messages: say the reply out loud too when you are sitting at the desk."""
        if self.cfg.get("speak_phone_replies") and self.presence.present and not self.presence.quiet \
                and self.alarm.state != "ringing" and not self.muted():
            threading.Thread(target=self.voice.speak, args=(reply["say"],), daemon=True).start()

    def voice_command(self, text):
        """A spoken command after "Freddy"."""
        low = text.lower().strip(" .!?")
        if low in STOP_WORDS or low in OVERRIDE_WORDS or low.startswith("stop"):
            r = self.alarm.stop("override" if low in OVERRIDE_WORDS else "voice")
            if r == "desk" or (not r and self.alarm.state != "ringing"):
                self.voice.speak(self.stop_reply(r))
            return
        if low.startswith("snooze"):
            if not self.alarm.snooze("voice"):
                self.voice.speak(self.t("Abhi koi alarm nahi baj raha.", "No alarm is ringing right now."))
            return
        reply = self.handle_text(text)
        self.db.log("voice", f"{text} -> {reply['text']}")
        self.voice.speak(reply["say"])

    def confirm_question(self, p):
        """The question asked back when an action was only guessed from the message."""
        i, t = p["intent"], p.get("alarm_time")
        days = ", ".join(d.title() for d in (p.get("days") or []))
        q = {"alarm_set": (f"Alarm {t} pe set karu?", f"Set the alarm to {t}?"),
             "alarm_days": (f"Alarm {t or self.cfg['alarm_time']}, din: {days}. Set karu?",
                            f"Set the alarm to {t or self.cfg['alarm_time']} on {days}?"),
             "alarm_off": ("Alarm off kar du?", "Turn the alarm off?"),
             "alarm_on": ("Alarm on kar du?", "Turn the alarm on?"),
             "lights_on": ("Lights on kar du?", "Turn the lights on?"),
             "lights_off": ("Lights off kar du?", "Turn the lights off?"),
             "goodnight": ("Sleep mode on kar du?", "Start sleep mode now?"),
             "wakeup": ("Sleep mode band karke morning brief du?", "End sleep mode and give you the morning brief?")}[i]
        return self.t(q[0] + " 'Haan' bolo toh kar dunga.", q[1] + " Say yes to confirm.")

    def handle_text(self, text):
        now = datetime.now()
        low = text.lower().strip(" .!?,")
        pending, self.pending = self.pending, None
        if pending and time.time() < pending["until"]:
            if YES.match(low):
                p = {**pending["p"], "sure": True}
                self.db.log("message", f"confirmed: {p['intent']}")
                return self.act(p, text, now)
            if NO.match(low):
                msg = self.t("Theek hai, kuch nahi badla.", "Okay, I left it as it is.")
                return {"text": msg, "say": msg}
        p = self.brain.parse(text, now)
        if p["intent"] in ACTION_INTENTS and not p.get("sure"):
            self.pending = {"p": p, "until": time.time() + 180}
            msg = self.confirm_question(p)
            self.db.log("message", f"{text} -> asked: {msg}")
            return {"text": msg, "say": msg}
        return self.act(p, text, now)

    def act(self, p, text, now):
        intent = p["intent"]
        if intent == "reminder" and p["due"]:
            self.db.add_reminder(p["text"], p["due"], "chat")
            when = self.fmt_when(p["due"], now)
            msg = self.t(f"Done! {when} baje yaad dila dunga: {p['text']}", f"Done! I'll remind you {when}: {p['text']}")
        elif intent in ("reminder", "reminder_no_time"):
            msg = self.t("Kab yaad dilana hai? Time bhi batao, jaise 'kal 9 baje' ya 'in 20 min'.",
                         "When should I remind you? Add a time, like 'tomorrow at 9' or 'in 20 min'.")
        elif intent == "alarm_set" and p["alarm_time"]:
            self.cfg.update({"alarm_time": p["alarm_time"], "alarm_enabled": True})
            nxt = self.next_alarm(now)
            msg = self.t(f"Alarm set: {p['alarm_time']}.", f"Alarm set for {p['alarm_time']}.")
            if nxt:
                msg += self.t(f" Agla alarm {self.fmt_when(nxt, now)}.", f" Next alarm: {self.fmt_when(nxt, now)}.")
        elif intent == "alarm_off":
            self.cfg.update({"alarm_enabled": False})
            msg = self.t("Alarm off kar diya.", "Alarm turned off.")
        elif intent == "alarm_on":
            self.cfg.update({"alarm_enabled": True})
            msg = self.t(f"Alarm on: {self.cfg['alarm_time']}.", f"Alarm is on: {self.cfg['alarm_time']}.")
        elif intent == "list":
            items = self.db.pending_reminders()[:8]
            nxt = self.next_alarm(now)
            lines = [f"- {r['text']} ({self.fmt_when(datetime.fromisoformat(r['due_at']), now)})" for r in items]
            msg = ("Reminders:\n" + "\n".join(lines) if lines
                   else self.t("Koi reminder pending nahi hai.", "No reminders pending."))
            msg += (self.t(f"\nAgla alarm: {self.fmt_when(nxt, now)}", f"\nNext alarm: {self.fmt_when(nxt, now)}") if nxt
                    else self.t("\nAlarm off hai.", "\nThe alarm is off."))
        elif intent == "alarm_days" and p.get("days"):
            self.cfg.update({"alarm_days": p["days"], "alarm_enabled": True})
            if p.get("alarm_time"):
                self.cfg.update({"alarm_time": p["alarm_time"]})
            nxt = self.next_alarm(now)
            msg = self.t(f"Alarm {self.cfg['alarm_time']}, din: {', '.join(p['days'])}.",
                         f"Alarm at {self.cfg['alarm_time']} on {', '.join(d.title() for d in p['days'])}.")
            if nxt:
                msg += self.t(f" Agla: {self.fmt_when(nxt, now)}.", f" Next: {self.fmt_when(nxt, now)}.")
        elif intent in ("lights_on", "lights_off"):
            if not self.lights.macs:
                msg = self.t("Koi light set nahi hai. Dashboard pe light chuno.", "No lights are set up yet; pick them on the dashboard.")
            else:
                n = self.lights.set(intent == "lights_on", 100, 4000)
                msg = (self.t("Lights on.", "Lights on.") if intent == "lights_on" else self.t("Lights off.", "Lights off.")) \
                    if n else self.t("Light jawab nahi de rahi.", "The lights did not answer.")
        elif intent == "check_alarm":
            r = self.alarm_check.run(notify=False)
            msg = r["summary"] if r else self.t("Check abhi chal raha hai.", "A check is already running.")
        elif intent == "goodnight":
            return self.goodnight("chat")
        elif intent == "wakeup":
            return self.wake_up("chat")
        else:
            facts = {"time": f"{now:%H:%M, %A %d %b}",
                     "pending reminders": self.reminders_text(now, now + timedelta(days=2), 5) or "none",
                     "next alarm": self.fmt_when(self.next_alarm(now), now) if self.next_alarm(now) else "off"}
            facts.update({"weather today": self.info.weather_today(),
                          "calendar today": self.info.events_text(now.date()),
                          "calendar tomorrow": self.info.events_text((now + timedelta(days=1)).date()),
                          "desk time": self.desk.week_text(now),
                          "how the alarm works": self.alarm_setup_text()})
            if self.cloud.enabled:
                facts["last night's sleep"] = self.sleep_text(now)
                facts["sleep this week"] = self.info.sleep_week_text(now)
                facts["training and food plan (from the coach)"] = (self.cloud.coach_today(now)
                                                                            or "not ready yet, it comes about 30 min after the alarm")
            return self.brain.chat_reply(text, facts)
        self.db.log("message", f"{text} -> {msg}")
        return {"text": msg, "say": msg}

    def alarm_setup_text(self):
        """Plain facts about the alarm setup, so chat can answer "what plays at the alarm?" and the like."""
        c = self.cfg
        music = (f"songs from your YouTube playlist, loaded muted {c.get('youtube_preload_min')} min early so the song "
                 f"starts at once; a local song from the songs folder plays only if YouTube fails"
                 if c.get("youtube_playlist") else "a local song from the songs folder (no YouTube playlist set)")
        lo, hi = c.get("alarm_volume_speaker") or [8, 20]
        names = c.get("light_names") or {}
        lights = ", ".join(names.get(m, m) for m in self.lights.macs) or "none"
        stop = ("only the camera stops it, when you are up at your desk (snooze still works)"
                if c.get("alarm_stop_mode") == "desk" else "the Stop button, on the PC, phone or watch")
        return (f"music: {music}; speaker: {c.get('alarm_speaker')} (volume {lo}% rising to {hi}% over "
                f"{c.get('alarm_ramp_min')} min), else {c.get('fallback_speaker')}; wake light: {lights}, warm "
                f"{c.get('wake_light_temp')} K rising {c.get('wake_light_from')}% to {c.get('wake_light_to')}% over "
                f"{c.get('wake_light_min')} min; stop: {stop}; phone backup after {c.get('backup_after_min')} min; "
                f"snooze {c.get('snooze_min')} min")

    # ---- web page ------------------------------------------------------------
    def speaker(self):
        t, st = self._speaker_cache
        if time.time() - t > 8:
            try:
                st = audio.speaker_status(self.cfg["alarm_speaker"])
            except Exception as e:
                st = {"found": False, "connected": False, "state": f"error: {e}"}
            self._speaker_cache = (time.time(), st)
        return st

    def state(self):
        now = datetime.now()
        nxt = self.next_alarm(now)
        p = self.presence
        return {
            "name": self.cfg["name"], "user": self.cfg["user_name"], "now": now.isoformat(timespec="seconds"),
            "presence": {"present": p.present, "status": p.status, "enrolled": p.matcher.enrolled, "quiet": p.quiet,
                         "last_seen": datetime.fromtimestamp(p.last_seen).isoformat(timespec="seconds") if p.last_seen else None,
                         "camera_paused": self.cfg["camera_paused"]},
            "remote": self.remote.info(),
            "lights": {"macs": self.lights.macs, "wake": {k: self.cfg.get("wake_light_" + k) for k in ("temp", "from", "to", "min")},
                       "off_after_min": self.cfg.get("lights_off_after_min")},
            "alarm_check": self.alarm_check.last,
            "check_min": self.cfg.get("alarm_check_before_bed_min"), "speak_phone_replies": self.cfg.get("speak_phone_replies"),
            "desk": {"today_min": self.desk.minutes(now.date()), "week": [m for _, m in self.desk.week(now)],
                     "break_min": self.cfg.get("desk_break_min")},
            "extras": {"weather_city": self.cfg.get("weather_city", ""), "weather": self.info.weather_today(),
                       "place": self.info.place_text(), "calendar": bool(self.info.calendar_url()), "sleep_week": self.info.sleep_week_text(now),
                       "sleep_last": self.info._cached("sleep_last", 300, lambda: self.sleep_text(now))},
            "listen": {"on": bool(self.cfg.get("voice_commands")), "status": self.listener.status,
                       "mic": self.cfg.get("mic"), "last": self.listener.last_heard and self.listener.last_heard[1]},
            "stop_mode": self.cfg.get("alarm_stop_mode", "button"), "face_frac": p.last_face_frac,
            "desk_face_min": self.cfg.get("desk_face_min"),
            "settings": setting_values(self.cfg),
            "skip": self.cfg.get("alarm_skip_date") or None,
            "quiet_until": self.cfg.get("quiet_until") if self.muted(now) else None,
            "alarm": {"enabled": self.cfg["alarm_enabled"], "time": self.cfg["alarm_time"], "days": self.cfg["alarm_days"],
                      "state": self.alarm.state, "next": nxt.isoformat(timespec="minutes") if nxt else None,
                      "playlist": self.cfg["youtube_playlist"], "speaker": self.speaker(), "speaker_used": self.alarm.speaker_used,
                      "backup_after_min": self.cfg["backup_after_min"], "snooze_min": self.cfg["snooze_min"],
                      "stop_when_seen": self.cfg["stop_alarm_when_seen"],
                      "system_volume": self.cfg.get("alarm_system_volume", 80),
                      "volume_speaker": self.cfg.get("alarm_volume_speaker"), "volume_other": self.cfg.get("alarm_volume_other"),
                      "ramp_min": self.cfg.get("alarm_ramp_min"), "fallback": self.cfg.get("fallback_speaker"),
                      "preload_min": self.cfg.get("youtube_preload_min"), "preloaded": self.alarm.preloaded,
                      "yt": self.alarm.yt_status() if self.alarm.yt else None},
            "bedtime": self.cfg["bedtime"], "goodnight_at": self.db.get("goodnight_at"),
            "sleep": {"active": self.sleep_active(datetime.now()), "since": self.db.get("goodnight_at"),
                      "settings": {k: self.cfg.get(k) for k in self.SLEEP_KEYS}},
            "greet_after_away_min": self.cfg["greet_after_away_min"],
            "reminders": self.db.pending_reminders(), "events": self.db.recent_events(12), "songs": self.db.recent_songs(5),
            "ntfy": {"topic": self.cfg["ntfy_topic"], "connected": self.ntfy.connected,
                     "url": f"{self.cfg['ntfy_server'].rstrip('/')}/{self.cfg['ntfy_topic']}"},
            "voice": {"voice": self.cfg["voice"], "language": self.cfg.get("language", "hinglish")},
            "brain": {"model": self.brain.engine(), "brain": self.cfg.get("brain", "ollama"),
                      "claude_model": self.cfg.get("claude_model", "haiku")},
            "greeting_ready": bool(self.greeting_cache),
            "cloud": self.cloud.status(),
        }

    def api(self, path, body):
        if path == "/api/remind":
            return self.handle_text(str(body.get("text", "")))
        if path == "/api/settings":
            changes = {k: v for k, v in dict(body).items() if k != "source"}
            try:
                changes = {k: clean_setting(k, v) for k, v in changes.items()}
            except (ValueError, TypeError) as e:
                return {"ok": False, "error": str(e)}
            if "youtube_playlist" in changes:
                m = re.search(r"[?&]list=([\w-]+)", changes["youtube_playlist"] or "")
                changes["youtube_playlist"] = m.group(1) if m else (changes["youtube_playlist"] or "").strip()
            self.cfg.update(changes)
            if {"voice", "language", "voice_speed", "user_name", "user_name_spoken", "brain", "claude_model"} & set(changes):
                self.greeting_cache = None      # it was written and voiced with the old settings
            if "weather_city" in changes:
                self.info._cache.pop("weather", None)
            return {"ok": True}
        if path == "/api/alarm/test":
            threading.Thread(target=self.alarm.test_ring, daemon=True).start()
            return {"ok": True}
        if path == "/api/alarm/rehearse":
            at = self.alarm.rehearse(float(body.get("in_min", 2)))
            return {"ok": True, "at": at.isoformat(timespec="seconds")}
        if path == "/api/alarm/stop":
            r = self.alarm.stop(body.get("source", "web"))
            return {"ok": r is True, "desk": r == "desk", "message": self.desk_text() if r == "desk" else None}
        if path == "/api/alarm/skip":           # skip only the next alarm (on: false undoes it)
            return self.skip_next(bool(body.get("on", True)))
        if path == "/api/quiet":                # do not disturb for `minutes` (0 = off)
            return self.set_quiet(body.get("minutes", 60))
        if path == "/api/alarm/snooze":
            return {"ok": self.alarm.snooze(body.get("source", "web"))}
        if path == "/api/alarm/pick":
            return {"index": self.alarm.pick(list(body.get("ids") or []))}
        if path == "/api/alarm/playing":
            self.db.song_played(body.get("source", "?"), body.get("ref", ""), body.get("title", ""))
            self.alarm.song = body.get("title")
            return {"ok": True}
        if path == "/api/speaker/connect":
            name = self.cfg["alarm_speaker"]
            sent = audio.reconnect(name)
            dev = audio.wait_connected(name, 12) if sent else None
            self._speaker_cache = (0, None)
            return {"ok": bool(dev), "speaker": self.speaker()}
        if path == "/api/test/greet":
            threading.Thread(target=self._test_greet, daemon=True).start()
            return {"ok": True}
        if path == "/api/test/goodnight":
            threading.Thread(target=self.goodnight, args=("test",), daemon=True).start()
            return {"ok": True}
        if path == "/api/test/phone":
            return {"ok": self.ntfy.send(self.t(
                f"{self.cfg['name']} se hello! Notifications aa rahe hain. Baat karni ho toh Freddy app ka Chat use karo.",
                f"Hello from {self.cfg['name']}! Notifications work. To talk to me, use Chat in the Freddy app."),
                tags=["wave"])}
        if path == "/api/alarm/check":
            return self.alarm_check.run(notify=bool(body.get("notify", True))) or {"running": True}
        if path == "/api/calendar":
            self.info.set_calendar_url(body.get("url", ""))
            return {"ok": True, "today": self.info.events_text(datetime.now().date())}
        if path == "/api/lights/discover":
            return {"lights": discover_lights()}
        if path == "/api/lights/all":
            from .smartlife import smartlife
            return {"lights": self.lights.all(bool(body.get("search"))), "names": self.cfg.get("light_names") or {},
                    "smartlife": smartlife.status}
        if path == "/api/smartlife/start":          # Smart Life sign-in: User Code in, QR code (SVG) out
            from .smartlife import smartlife
            try:
                return {"ok": True, "svg": smartlife.start(body.get("user_code"))}
            except Exception as e:
                return {"ok": False, "error": str(e)}
        if path == "/api/smartlife/poll":
            from .smartlife import smartlife
            try:
                return smartlife.poll()
            except Exception as e:
                log.warning("Smart Life sign-in: %s", e)
                return {"state": "error", "status": str(e)}
        if path == "/api/smartlife/refresh":
            from .smartlife import smartlife
            try:
                return {"ok": True, "devices": smartlife.refresh(), "status": smartlife.status}
            except Exception as e:
                return {"ok": False, "error": str(e)}
        if path == "/api/lights/alarm":            # mark or unmark one light as an alarm light
            from .lights import norm
            mac, on = norm(body.get("mac", "")), bool(body.get("on"))
            cur = [m for m in self.lights.macs if m != mac] + ([mac] if on else [])
            self.cfg.update({"alarm_lights": cur})
            return {"ok": True, "alarm_lights": cur}
        if path == "/api/lights/control":
            try:
                return {"ok": True, "set": self.lights.control(str(body.get("mac", "")), body.get("on"),
                                                               body.get("dimming"), body.get("temp"), body.get("color"))}
            except Exception as e:
                return {"ok": False, "error": str(e)}
        if path == "/api/lights/name":
            names = dict(self.cfg.get("light_names") or {})
            from .lights import norm
            mac, name = norm(body.get("mac", "")), str(body.get("name", "")).strip()[:40]
            if name:
                names[mac] = name
            else:
                names.pop(mac, None)
            self.cfg.update({"light_names": names})
            return {"ok": True}
        if path == "/api/lights/set":
            return {"answered": self.lights.set(bool(body.get("on")), body.get("dimming", 100), body.get("temp", 4000))}
        if path == "/api/sleep":                 # the Sleep button (dashboard or phone app): sleep mode now
            if self.sleep_active(datetime.now()):
                return {"ok": True, "already": True}
            threading.Thread(target=self.goodnight, args=(str(body.get("source") or "button"),), daemon=True).start()
            return {"ok": True}
        if path == "/api/wakeup":                # "I'm up": end quiet mode and speak the morning brief
            line = self.wake_up(str(body.get("source") or "web"))
            if not self.presence.present:
                threading.Thread(target=self.voice.speak, args=(line["say"],), daemon=True).start()
            return {"ok": True, "text": line["text"]}
        if path == "/api/voice":                 # the phone app's mic: text from its speech recogniser
            text = str(body.get("text", "")).strip()[:500]
            if not text:
                return {"ok": False, "error": "nothing heard"}
            reply = self.phone_voice(text)
            self.cloud.voice_to_chat(text, reply["text"])
            return {"ok": True, "text": reply["text"], "say": reply["say"]}
        if path == "/api/remote/rotate":         # new camera secret (dashboard or phone)
            return self.remote.rotate()
        if path == "/api/camera/cloud":          # the phone watching the camera away from home
            return self.remote.cloud_watch(body.get("seconds", 60), bool(body.get("on", True)))
        if path == "/api/say":
            threading.Thread(target=self.voice.speak, args=(str(body.get("text", "")),), daemon=True).start()
            return {"ok": True}
        if path == "/api/cloud/link":
            if not self.cloud.enabled:
                return {"ok": False, "error": "Put the Supabase secret key in data\\supabase.key first."}
            try:
                return {"ok": True, **self.cloud.link_phone(str(body.get("email", "")))}
            except Exception as e:
                return {"ok": False, "error": str(e)}
        if path == "/api/reminders/cancel":
            self.db.set_reminder_status(int(body["id"]), "cancelled")
            return {"ok": True}
        raise KeyError(path)

    def _test_greet(self):
        line = self.greeting_line(datetime.now(), None)
        self.voice.speak(line["say"])
        self.db.log("greeted", "test: " + line["text"])

    # ---- main loop -----------------------------------------------------------
    def tick(self):
        now = datetime.now()
        today = now.date().isoformat()
        at = self.alarm_on(now)
        if at:
            before = at - timedelta(minutes=float(self.cfg["connect_before_min"]))
            if before <= now < at and self.db.get("alarm_prepared") != today:
                self.db.set("alarm_prepared", today)
                threading.Thread(target=self.alarm.prepare, args=(at,), daemon=True).start()
            if before <= now < at and self.cfg["camera_paused"] and self.db.get("alarm_camera_resumed") != today:
                self.db.set("alarm_camera_resumed", today)     # once: pausing again after this sticks
                self.cfg.update({"camera_paused": False})       # so desk mode can stop the alarm
                self.db.log("camera", f"resumed for the {at:%H:%M} alarm")
                log.info("camera was paused: resumed %s min before the alarm", self.cfg["connect_before_min"])
            pre =float(self.cfg.get("youtube_preload_min") or 0)
            if pre and at - timedelta(minutes=pre) <= now < at and self.db.get("alarm_preloaded") != today:
                self.db.set("alarm_preloaded", today)
                threading.Thread(target=self.alarm.preload, args=(at,), daemon=True).start()
            if at <= now < at + timedelta(minutes=30) and self.db.get("alarm_fired") != today:
                self.db.set("alarm_fired", today)
                threading.Thread(target=self.alarm.fire, daemon=True).start()
        self.alarm.check_snooze()
        self.desk.tick(now)
        gn = self.db.get("goodnight_at")
        if gn and self.alarm.stopped_at and not self.alarm.test \
                and self.alarm.stopped_at > datetime.fromisoformat(gn).timestamp():
            self.db.set("alarm_stopped_after_gn", gn)        # you are up: camera back on
        night = self.night_key(now)
        bt = self.bedtime_for(night)
        chk = float(self.cfg.get("alarm_check_before_bed_min") or 0)
        if chk and bt - timedelta(minutes=chk) <= now < bt + timedelta(hours=2) \
                and self.db.get("alarm_check_night") != night and self.next_alarm(now):
            self.db.set("alarm_check_night", night)
            start_check(self)
        if bt <= now < bt + timedelta(hours=3) and self.db.get("goodnight_night") != night:
            threading.Thread(target=self.goodnight, daemon=True).start()
            self.db.set("goodnight_night", night)
        self.presence.quiet = self.night_quiet(now)
        if self.db.get("sleep_mic_restore") and not self.sleep_active(now):
            self.db.set("sleep_mic_restore", "")
            self.cfg.update({"voice_commands": True})
            log.info("sleep mode over: voice commands back on")
        for r in self.db.due_reminders(now):
            threading.Thread(target=self.deliver, args=(r,), daemon=True).start()

    def run(self):
        setup_logging()
        try:
            start_server(self)
        except OSError:
            log.error("port %s is busy: is Freddy already running?", self.cfg["port"])
            sys.exit(1)
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)   # keep the PC awake for alarms
        self.ntfy.start()
        self.cloud.start()
        self.presence.start()
        self.remote.start()
        self.listener.start()
        threading.Thread(target=self._prepare_loop, daemon=True, name="prepare").start()
        self.alarm.resume()                     # a crash while ringing must not silence the alarm for the day
        log.info("%s is running on http://127.0.0.1:%s", self.cfg["name"], self.cfg["port"])
        self.db.log("start", f"{self.cfg['name']} started")
        last = self.db.get("online_msg_at")
        if not last or datetime.now() - datetime.fromisoformat(last) > timedelta(hours=12):
            self.db.set("online_msg_at", datetime.now().isoformat(timespec="seconds"))
            self.ntfy.send(self.t(
                f"{self.cfg['name']} online hai. Baat karni ho toh Freddy app ka Chat use karo.",
                f"{self.cfg['name']} is online. To talk to me, use Chat in the Freddy app."), tags=["wave"])
        while True:
            try:
                self.tick()
            except Exception:
                log.exception("tick failed")
            time.sleep(5)


def setup_logging():
    DATA.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    fh = logging.handlers.RotatingFileHandler(DATA / "freddy.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(fmt)
    root.addHandler(fh)
    if sys.stdout and sys.stdout.isatty():
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        root.addHandler(sh)
