"""Alarm times, nights and sleep mode."""
from datetime import datetime


def test_next_alarm_skips_off_days(app):
    app.cfg.update({"alarm_enabled": True, "alarm_time": "07:00", "alarm_days": ["mon", "tue", "wed", "thu", "fri"]})
    fri_evening = datetime(2026, 12, 18, 20, 0)               # a Friday
    assert app.next_alarm(fri_evening) == datetime(2026, 12, 21, 7, 0)   # Monday


def test_next_alarm_off(app):
    app.cfg.update({"alarm_enabled": False})
    assert app.next_alarm(datetime(2026, 12, 18, 20, 0)) is None


def test_bedtime_after_midnight_belongs_to_the_evening_before(app):
    app.cfg.update({"bedtime": "01:30"})
    now = datetime(2026, 12, 17, 0, 40)
    night = app.night_key(now)
    assert night == "2026-12-16"
    assert app.bedtime_for(night) == datetime(2026, 12, 17, 1, 30)


def test_sleep_mode_until_the_alarm(app):
    app.cfg.update({"alarm_enabled": True, "alarm_time": "10:18", "alarm_days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]})
    app.db.set("goodnight_at", "2026-12-17T00:09:30")
    assert app.sleep_active(datetime(2026, 12, 17, 3, 0))
    assert not app.sleep_active(datetime(2026, 12, 17, 10, 19))


def test_sleep_mode_ends_when_you_are_up(app):
    app.db.set("goodnight_at", "2026-12-17T00:09:30")
    app.db.set("alarm_stopped_after_gn", "2026-12-17T00:09:30")
    assert not app.sleep_active(datetime(2026, 12, 17, 3, 0))
