"""Guessed actions wait for a yes; clear commands go straight through."""


def test_clear_command_acts(app):
    r = app.handle_text("alarm 6:30")
    assert r["text"] == "done" and app.acted[0]["alarm_time"] == "06:30"


def test_guess_is_asked_then_done_on_yes(app):
    app.cfg.update({"language": "english"})
    r = app.handle_text("the alarm at 8 was too loud")
    assert "Set the alarm to 08:00?" in r["text"] and not app.acted
    r = app.handle_text("yes")
    assert r["text"] == "done" and app.acted[0]["intent"] == "alarm_set" and app.acted[0]["sure"]


def test_guess_dropped_on_no(app):
    app.cfg.update({"language": "english"})
    app.brain.model_intent = {"intent": "goodnight"}
    app.handle_text("good night so save your work and get some")
    r = app.handle_text("no")
    assert "left it" in r["text"] and not app.acted


def test_guess_expires(app):
    app.brain.model_intent = {"intent": "goodnight"}
    app.handle_text("good night so save your work and get some")
    app.pending["until"] = 0
    app.brain.model_intent = {"intent": "chat"}
    app.handle_text("yes")
    assert app.acted[0]["intent"] == "chat"


def test_other_message_drops_the_question(app):
    app.brain.model_intent = {"intent": "goodnight"}
    app.handle_text("good night so save your work and get some")
    app.brain.model_intent = {"intent": "chat"}
    app.handle_text("what's the weather")
    app.handle_text("yes")
    assert all(p["intent"] == "chat" for p in app.acted)
