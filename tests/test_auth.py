import stat

from streamduck import auth as auth_module
from streamduck.auth import MAX_ATTEMPTS
from streamduck.store import write_private


def test_code_works_only_once(auth):
    code = auth.create_code()
    token = auth.redeem(code)
    assert auth.is_valid(token)
    assert auth.redeem(code) is None


def test_expired_code_is_rejected(auth, monkeypatch):
    code = auth.create_code()
    now = auth_module.time.time()
    monkeypatch.setattr(auth_module.time, "time", lambda: now + auth_module.CODE_TTL_SECONDS + 1)
    assert auth.redeem(code) is None


def test_correct_code_is_rejected_after_too_many_wrong_tries(auth):
    code = auth.create_code()
    for _ in range(MAX_ATTEMPTS):
        assert auth.redeem("wrong") is None
    assert auth.redeem(code) is None


def test_token_is_not_stored_in_plain_text_and_file_is_private(auth, config):
    token = auth.redeem(auth.create_code())
    path = config.state_dir / "devices.json"
    assert token not in path.read_text()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_revoked_token_is_invalid(auth):
    token = auth.redeem(auth.create_code())
    auth.revoke_all()
    assert not auth.is_valid(token)
    assert not auth.is_valid(None)


def test_idle_device_loses_access(auth, monkeypatch):
    token = auth.redeem(auth.create_code())
    start = auth_module.time.time()
    half = auth_module.IDLE_SECONDS * 0.6
    monkeypatch.setattr(auth_module.time, "time", lambda: start + half)
    assert auth.is_valid(token)  # Using the device extends its access.
    monkeypatch.setattr(auth_module.time, "time", lambda: start + 2 * half)
    assert auth.is_valid(token)
    monkeypatch.setattr(auth_module.time, "time", lambda: start + 4 * half)
    assert not auth.is_valid(token)


def test_device_count_is_limited_and_old_format_is_invalid(auth, config):
    write_private(config.state_dir / "devices.json", ["old-hash"])
    tokens = [auth.redeem(auth.create_code()) for _ in range(auth_module.MAX_DEVICES + 1)]
    assert len(auth.devices()) == auth_module.MAX_DEVICES
    assert not auth.is_valid(tokens[0])
    assert auth.is_valid(tokens[-1])


def test_device_name_comes_from_the_user_agent():
    agent = "Mozilla/5.0 (Linux; Android 10; SAMPLE-1 Build/ABC1; wv) AppleWebKit"
    assert auth_module.device_name(agent) == "SAMPLE-1"
    assert auth_module.device_name("Mozilla/5.0 (X11; Linux)") == "Computer browser"
