import pytest

from streamduck.config import DEFAULT_PORT, HOST, ConfigError, load_config


def test_default_port_is_used():
    assert load_config({}).port == DEFAULT_PORT


def test_port_is_read_from_the_environment():
    assert load_config({"STREAMDUCK_PORT": "9000"}).port == 9000


@pytest.mark.parametrize("value", ["", "abc", "80", "70000", "-1"])
def test_invalid_port_is_rejected(value):
    with pytest.raises(ConfigError):
        load_config({"STREAMDUCK_PORT": value})


def test_service_listens_only_on_localhost():
    assert HOST == "127.0.0.1"
