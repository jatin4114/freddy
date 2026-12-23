"""ntfy: only Stop or Snooze with a code Freddy made."""
import time

from freddy.notify import Ntfy


def make():
    return Ntfy({"ntfy_topic": "t", "ntfy_server": "https://ntfy.example", "name": "Freddy"}, None, None)


def test_button_carries_a_code_that_works():
    n = make()
    body = n.button("Stop", "stop")["body"]
    action, code = body.split()
    assert action == "stop" and len(code) >= 16
    assert n.check_button(body) == "stop"
    assert n.check_button(f"snooze {code}") == "snooze"


def test_typed_or_guessed_messages_are_ignored():
    n = make()
    n.button("Stop", "stop")
    assert n.check_button("stop") is None
    assert n.check_button("stop wrongcode") is None
    assert n.check_button("alarm off") is None
    assert n.check_button("good night") is None


def test_codes_expire():
    n = make()
    body = n.button("Stop", "stop")["body"]
    for c in n.codes:
        n.codes[c] = time.time() - 1
    assert n.check_button(body) is None
