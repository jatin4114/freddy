"""Desk time: minutes at the desk per day, a stand-up nudge after a long stretch, and a nudge when it is very late."""
import logging
import threading
import time
from datetime import datetime, timedelta

log = logging.getLogger("freddy.desk")


class DeskTime:
    def __init__(self, app):
        self.app = app
        self._last_tick = None
        self._pending = 0.0            # seconds not yet written to the database
        self.session_start = None      # when the current stretch at the desk began
        self._absent_since = None
        self._last_nudge = 0.0

    @staticmethod
    def _key(day):
        return f"desk_{day.isoformat()}"

    def minutes(self, day):
        extra = self._pending if day == datetime.now().date() else 0
        return int((float(self.app.db.get(self._key(day)) or 0) + extra) // 60)

    def week(self, now=None):
        """[(day, minutes)] for the last 7 days, oldest first."""
        today = (now or datetime.now()).date()
        return [(today - timedelta(days=i), self.minutes(today - timedelta(days=i))) for i in range(6, -1, -1)]

    def week_text(self, now=None):
        days = self.week(now)
        total = sum(m for _, m in days)
        if not total:
            return None
        return (f"{total // 60} h {total % 60} min at the desk in the last 7 days; today {days[-1][1] // 60} h "
                f"{days[-1][1] % 60} min; most on {max(days, key=lambda d: d[1])[0]:%A}")

    def tick(self, now):
        app, cfg, p = self.app, self.app.cfg, self.app.presence
        t = time.time()
        dt = 0 if self._last_tick is None else min(t - self._last_tick, 30)
        self._last_tick = t
        if p.present and not p.quiet:
            self._pending += dt
            self._absent_since = None
            if self.session_start is None:
                self.session_start = t
        else:
            self._absent_since = self._absent_since or t
            if t - self._absent_since > 5 * 60:
                self.session_start = None          # a real break
        if self._pending >= 60:
            key = self._key(now.date())
            app.db.set(key, str(float(app.db.get(key) or 0) + self._pending))
            self._pending = 0.0
        if not p.present or p.quiet or app.alarm.state == "ringing" or app.muted(now):
            return
        brk = float(cfg.get("desk_break_min") or 0)
        if brk and self.session_start and t - self.session_start >= brk * 60 and t - self._last_nudge >= brk * 60:
            self._last_nudge = t
            mins = int((t - self.session_start) // 60)
            self.session_start = t                 # count the next stretch from here
            self._say("Jatin has been sitting at his desk without a break. Nudge him, kindly and briefly, to stand "
                      "up, stretch and drink some water.", {"sitting for": f"{mins} min", "time": f"{now:%H:%M}"},
                      "desk break")
        night = app.night_key(now)
        late = float(cfg.get("late_nudge_after_bed_min") or 0)
        bt = app.bedtime_for(night)
        if late and bt + timedelta(minutes=late) <= now < bt + timedelta(hours=6) \
                and app.db.get("late_nudge_night") != night:
            app.db.set("late_nudge_night", night)
            facts = {"time": f"{now:%H:%M}", "bedtime": cfg["bedtime"],
                     "next alarm": f"{app.next_alarm(now):%H:%M}" if app.next_alarm(now) else "off"}
            trend = app.info.sleep_week_text(now) if hasattr(app, "info") else None
            if trend:
                facts["sleep this week"] = trend
            self._say("It is well past Jatin's bedtime and he is still at his desk. Tell him the time and nudge him "
                      "to go to sleep, in one or two short sentences.", facts, "late nudge")

    def _say(self, situation, facts, what):
        def run():
            line = self.app.brain.line(situation, facts, fallback="reminder")
            if self.app.voice.speak(line["say"]):
                self.app.db.log(what, line["text"])
                log.info("%s: %s", what, line["text"])
        threading.Thread(target=run, daemon=True).start()
