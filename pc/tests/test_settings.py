"""The shared settings list (web and phone draw from it), skip-next-alarm and do not disturb."""
from datetime import datetime, timedelta

import pytest

from freddy.config import DEFAULTS, EDITABLE
from freddy.settings_schema import FIELDS, SCHEMA, clean


def test_every_field_is_editable_and_has_a_default():
    for key in FIELDS:
        assert key in EDITABLE, key
        assert key in DEFAULTS, key


def test_defaults_pass_their_own_checks():
    for key, f in FIELDS.items():
        clean(key, DEFAULTS[key])


def test_show_if_points_at_real_fields():
    for g in SCHEMA:
        for f in g["fields"]:
            for k in f.get("show_if", {}):
                assert k in FIELDS


@pytest.mark.parametrize("key,given,stored", [
    ("alarm_time", "6:05", "06:05"),
    ("snooze_min", "500", 60),
    ("voice_speed", 0.1, 0.7),
    ("alarm_days", ["Sun", "mon", "nope"], ["mon", "sun"]),
    ("alarm_volume_speaker", [-5, 300], [0, 100]),
    ("camera_index", "1", 1),
    ("remote_cloud_width", "480", 480),
    ("alarm_enabled", "false", False),
])
def test_values_are_cleaned(key, given, stored):
    assert clean(key, given) == stored


@pytest.mark.parametrize("key,bad", [("alarm_time", "25:00"), ("voice", "robot"), ("sleep_lights", "explode")])
def test_bad_values_are_refused(key, bad):
    with pytest.raises(ValueError):
        clean(key, bad)


def test_settings_api_refuses_bad_value_and_keeps_old(app):
    before = app.cfg["alarm_time"]
    r = app.api("/api/settings", {"alarm_time": "99:99"})
    assert r["ok"] is False and app.cfg["alarm_time"] == before
    assert app.api("/api/settings", {"snooze_min": 7, "source": "phone app"})["ok"]
    assert app.cfg["snooze_min"] == 7


def test_skip_next_alarm_only(app):
    app.cfg.update({"alarm_enabled": True, "alarm_time": "07:00", "alarm_days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]})
    now = datetime.now()
    first = app.next_alarm(now)
    r = app.skip_next(True)
    assert r["ok"] and r["skip"] == first.date().isoformat()
    assert app.next_alarm(now) == first + timedelta(days=1)
    app.skip_next(False)
    assert app.next_alarm(now) == first


def test_quiet_mutes_and_ends(app):
    assert not app.muted()
    app.set_quiet(30)
    assert app.muted()
    assert not app.muted(datetime.now() + timedelta(minutes=31))
    app.set_quiet(0)
    assert not app.muted()
