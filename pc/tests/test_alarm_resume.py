"""A restart while the alarm rings or is snoozed carries on instead of going quiet for the day."""
import json
import time
from datetime import datetime


def save(app, **live):
    app.db.set("alarm_live", json.dumps({"date": datetime.now().date().isoformat(), "started": time.time() - 60, **live}))


def test_resumes_ringing(app, monkeypatch):
    fired = []
    monkeypatch.setattr(app.alarm, "fire", lambda **k: fired.append(k))
    save(app, state="ringing", snooze_until=None)
    app.alarm.resume()
    time.sleep(0.2)
    assert fired == [{"again": True}]


def test_resumes_snooze(app):
    until = time.time() + 300
    save(app, state="snoozed", snooze_until=until)
    app.alarm.resume()
    assert app.alarm.state == "snoozed" and app.alarm.snooze_until == until


def test_old_ring_is_dropped(app, monkeypatch):
    fired = []
    monkeypatch.setattr(app.alarm, "fire", lambda **k: fired.append(k))
    app.db.set("alarm_live", json.dumps({"date": "2026-01-01", "state": "ringing", "started": 0}))
    app.alarm.resume()
    assert not fired


def test_save_clears_after_stop(app):
    app.alarm.state, app.alarm.test, app.alarm.alarm_date = "ringing", False, "2026-12-17"
    app.alarm._save()
    assert json.loads(app.db.get("alarm_live"))["state"] == "ringing"
    app.alarm.state = "stopped"
    app.alarm._save()
    assert app.db.get("alarm_live") == ""
