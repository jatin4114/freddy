"""Only clear commands change the alarm, the lights or sleep mode; questions and guesses are asked back."""
import pytest

from freddy.brain import QUESTION, command_text, strict_command


@pytest.mark.parametrize("text,intent,time", [
    ("alarm 6:30", "alarm_set", "06:30"),
    ("Freddy, set alarm for 7 am please", "alarm_set", "07:00"),
    ("set the alarm to 6:30 pm", "alarm_set", "18:30"),
    ("wake me up at 6", "alarm_set", "06:00"),
    ("7 baje ka alarm laga do", "alarm_set", "07:00"),
    ("set the alarm to 6:45 on weekdays", "alarm_days", "06:45"),
    ("alarm off", "alarm_off", None),
    ("turn off the alarm", "alarm_off", None),
    ("alarm on", "alarm_on", None),
    ("lights off", "lights_off", None),
    ("turn on the lights", "lights_on", None),
    ("batti bujha do", "lights_off", None),
    ("good night", "goodnight", None),
    ("Good night Freddy!", "goodnight", None),
    ("going to sleep", "goodnight", None),
    ("sleep mode on", "goodnight", None),
    ("I'm up", "wakeup", None),
    ("good morning", "wakeup", None),
    ("gm", "wakeup", None),
])
def test_clear_commands_act_at_once(text, intent, time):
    p = strict_command(text)
    assert p and p["intent"] == intent and p["sure"] is True
    assert p["alarm_time"] == time


@pytest.mark.parametrize("text", [
    "the alarm at 8 was too loud",
    "is the alarm all set for 7",
    "why did my alarm not ring at 6:30",
    "what time should I wake up tomorrow",
    "how was my sleep, I woke up twice",
    "good night so save your work and get some",
    "why are the lights off",
    "alarm 25:00",
])
def test_other_phrases_are_not_clear_commands(text):
    assert strict_command(text) is None


def test_weekday_days():
    assert strict_command("alarm 6:45 on weekends")["days"] == ["sat", "sun"]
    assert strict_command("alarm 6:45 every day")["days"] == ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def test_command_text_drops_politeness():
    assert command_text("Hey Freddy, can you please turn off the alarm now!") == "turn off the alarm"


def test_questions():
    assert QUESTION.search("why did it ring")
    assert QUESTION.search("alarm at 7?")
    assert not QUESTION.search("alarm at 7")


@pytest.mark.parametrize("text,intent", [
    ("the alarm at 8 was too loud", "alarm_set"),            # a guess: asked back, never done at once
    ("is the alarm all set for 7", "check_alarm"),            # only reads
    ("why did my alarm not ring at 6:30", "chat"),
    ("what time should I wake up tomorrow", "chat"),
    ("how was my sleep, I woke up twice", "chat"),
    ("why are the lights off", "chat"),
])
def test_parse_without_the_model(app, text, intent):
    p = app.brain.parse(text)
    assert p["intent"] == intent and not p.get("sure")


def test_model_guess_is_not_sure(app):
    app.brain.model_intent = {"intent": "goodnight"}
    p = app.brain.parse("good night so save your work and get some")
    assert p["intent"] == "goodnight" and not p.get("sure")
