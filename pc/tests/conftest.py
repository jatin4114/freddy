"""Shared fakes: an App with a temporary config and database, without camera, speaker, network or AI."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from freddy.alarm import Alarm  # noqa: E402
from freddy.app import App  # noqa: E402
from freddy.config import Config  # noqa: E402
from freddy.db import DB  # noqa: E402


class FakeBrain:
    """Plays the model's part: whatever intent the test sets, for messages the rules do not settle."""

    def __init__(self, cfg):
        from freddy.brain import Brain
        self.real = Brain(cfg)
        self.model_intent = {"intent": "chat"}
        self.real._chat = lambda *a, **k: dict(self.model_intent)

    def parse(self, text, now=None):
        return self.real.parse(text, now)


class FakeCloud:
    enabled = False

    def alarm_event(self, *a, **k):
        pass

    def kick(self):
        pass


class FakeNtfy:
    def __init__(self):
        self.sent = []

    def send(self, *a, **k):
        self.sent.append(a)
        return True

    def button(self, label, body):
        return {"label": label, "body": body}


@pytest.fixture
def app(tmp_path):
    a = App.__new__(App)
    a.cfg = Config(tmp_path / "config.json")
    a.db = DB(tmp_path / "freddy.db")
    a.brain = FakeBrain(a.cfg)
    a.cloud = FakeCloud()
    a.ntfy = FakeNtfy()
    a.pending = None
    a.alarm = Alarm(a)
    a.acted = []
    a.act = lambda p, text, now: a.acted.append(p) or {"text": "done", "say": "done"}
    return a
