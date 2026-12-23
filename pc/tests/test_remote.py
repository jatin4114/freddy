"""The phone camera: local addresses only, and a secret that can be changed."""
from freddy import remote


def test_local_addresses():
    assert remote.is_local("192.168.68.126")
    assert remote.is_local("100.101.5.9")                    # Tailscale
    assert not remote.is_local("8.8.8.8")
    assert not remote.is_local("100.128.0.1")


def test_new_token(tmp_path, monkeypatch):
    monkeypatch.setattr(remote, "TOKEN_FILE", tmp_path / "remote.token")
    first = remote.token()
    second = remote.new_token()
    assert first != second and remote.token() == second and len(second) >= 30
