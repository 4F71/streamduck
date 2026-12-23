import pytest

from streamduck import pin as pin_module
from streamduck.git_local import SECRET_FILE
from streamduck.lyrics import parse_words
from streamduck.pin import MAX_ATTEMPTS, PinLock, is_pin

PUSH = "/api/git/owner/repo/push"


def test_correct_pin_unlocks_only_that_device_for_a_while(tmp_path, monkeypatch):
    lock = PinLock(tmp_path / "pin.json")
    assert lock.is_open("a")
    lock.save("1234")
    assert "1234" not in (tmp_path / "pin.json").read_text()
    assert not lock.is_open("a")
    assert lock.unlock("a", "1234")
    assert lock.is_open("a")
    assert not lock.is_open("b")
    now = pin_module.time.monotonic()
    monkeypatch.setattr(pin_module.time, "monotonic", lambda: now + pin_module.UNLOCK_SECONDS + 1)
    assert not lock.is_open("a")


def test_correct_pin_must_wait_after_too_many_wrong_tries(tmp_path):
    lock = PinLock(tmp_path / "pin.json")
    lock.save("1234")
    for _ in range(MAX_ATTEMPTS):
        assert not lock.unlock("a", "0000")
    assert lock.is_waiting
    assert not lock.unlock("a", "1234")


@pytest.mark.parametrize("value", [None, 1234, "123", "123456789", "12a4", "١٢٣٤"])
def test_invalid_pin_format_is_rejected(value):
    # The last value is 1234 in Arabic digits, which str.isdigit() accepts.
    assert not is_pin(value)


async def test_push_and_merge_ask_for_the_pin_when_one_is_set(client, paired, services):
    assert (await client.post(PUSH, headers=paired, json={})).status != 423
    services.pin.save("1234")
    assert (await client.post(PUSH, headers=paired, json={})).status == 423
    merge = await client.post("/api/github/owner/repo/merge", headers=paired, json={"number": 1})
    assert merge.status == 423
    wrong = await client.post("/api/pin", headers=paired, json={"pin": "9999"})
    assert wrong.status == 403
    assert (await client.post("/api/pin", headers=paired, json={"pin": "1234"})).status == 200
    assert (await client.post(PUSH, headers=paired, json={})).status == 200


@pytest.mark.parametrize(
    "path",
    [".netrc", "a/.git-credentials", ".aws/credentials", "x/service-account-prod.json"]
    + ["vault.kdbx", ".ssh/config", "secret.yaml", "home.ovpn", "data.sqlite3", ".env.local"],
)
def test_secret_files_are_recognised(path):
    assert SECRET_FILE.search(path)


@pytest.mark.parametrize(
    "path", ["src/token.py", "docs/secrets-explained.md", ".env.example", "a.json"]
)
def test_ordinary_files_are_not_treated_as_secret(path):
    assert not SECRET_FILE.search(path)


def test_lyrics_keep_no_as_text_and_reject_yaml_aliases():
    text = "lines:\n- text: no\n  start_ms: 1000\n"
    assert parse_words(text)[0]["text"] == "no"
    assert parse_words("a: &a [x, x]\nlines:\n- text: *a\n  start_ms: 1\n") == []


@pytest.mark.parametrize("value", ["nan", "inf", "none"])
def test_lyrics_with_invalid_time_are_rejected(value):
    assert parse_words(f"lines:\n- text: a\n  start_ms: {value}\n") == []
