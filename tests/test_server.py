import asyncio
from datetime import UTC, datetime

import pytest

from streamduck import apps
from streamduck.apps import LaunchError


@pytest.mark.parametrize("name", ["localhost", "127.0.0.1"])
async def test_health_answers_on_local_addresses(client, config, name):
    response = await client.get("/api/health", headers={"Host": f"{name}:{config.port}"})
    assert response.status == 200
    assert await response.json() == {"status": "ok"}


@pytest.mark.parametrize("path", ["/", "/static/app.js", "/static/manifest.webmanifest"])
async def test_panel_files_have_security_headers(client, local, path):
    response = await client.get(path, headers=local)
    assert response.status == 200
    assert "default-src 'self'" in response.headers["Content-Security-Policy"]


@pytest.mark.parametrize("path", ["/", "/api/health", "/events"])
@pytest.mark.parametrize("host", ["evil.example", "localhost:1", "192.0.2.1:8420"])
async def test_unknown_host_is_rejected(client, path, host):
    response = await client.get(path, headers={"Host": host})
    assert response.status == 403


async def test_path_traversal_is_blocked(client, paired):
    response = await client.get("/static/%2e%2e/config.py", headers=paired)
    assert response.status in {403, 404}


@pytest.mark.parametrize("path", ["/events", "/api/session", "/api/art", "/api/layout"])
async def test_unpaired_device_cannot_read(client, local, path):
    assert (await client.get(path, headers=local)).status == 401


@pytest.mark.parametrize("path", ["/api/apps/geary", "/api/media/next"])
async def test_unpaired_device_cannot_send_commands(client, local, path):
    assert (await client.post(path, headers=local)).status == 401


@pytest.mark.parametrize("origin", [None, "null", "https://evil.example"])
async def test_command_from_another_site_is_rejected(client, paired, services, origin):
    headers = {key: value for key, value in paired.items() if key != "Origin"}
    if origin:
        headers["Origin"] = origin
    assert (await client.post("/api/media/next", headers=headers)).status == 403
    assert services.media.calls == []


async def test_correct_code_pairs_the_device(client, local, auth):
    response = await client.post("/api/pair", headers=local, json={"code": auth.create_code()})
    assert response.status == 200
    cookie = response.headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie
    headers = {**local, "Cookie": cookie.split(";")[0]}
    assert (await client.get("/api/session", headers=headers)).status == 200


@pytest.mark.parametrize("body", ["{}", "[]", "garbage", '{"code": 12345678}', '{"code": "0"}'])
async def test_invalid_pairing_request_is_rejected(client, local, auth, body):
    auth.create_code()
    response = await client.post("/api/pair", headers=local, data=body)
    assert response.status in {400, 403}
    assert "Set-Cookie" not in response.headers


async def test_stream_sends_state_and_reading_stops_on_disconnect(client, paired, services):
    assert services.reads == 0
    response = await client.get("/events", headers=paired)
    async with asyncio.timeout(2):
        first = await response.content.readuntil(b"\n\n")
        await response.content.readuntil(b"\n\n")
    assert first.startswith(b"event: system\ndata: ")
    response.close()
    await asyncio.sleep(0.3)
    after_close = services.reads
    await asyncio.sleep(0.2)
    assert services.reads == after_close


async def test_revoking_access_ends_the_open_stream(client, paired, auth):
    response = await client.get("/events", headers=paired)
    async with asyncio.timeout(2):
        await response.content.readuntil(b"\n\n")
        auth.revoke_all()
        await response.content.read()
    assert response.content.at_eof()


async def test_shutdown_ends_the_open_stream(client, paired):
    response = await client.get("/events", headers=paired)
    async with asyncio.timeout(2):
        await response.content.readuntil(b"\n\n")
        await client.app.shutdown()
        await response.content.read()
    assert response.content.at_eof()


async def test_listed_program_opens(client, paired, monkeypatch):
    opened = []

    async def fake_launch(app):
        opened.append(app.desktop_id)

    monkeypatch.setattr(apps, "launch", fake_launch)
    monkeypatch.setattr(apps, "find_processes", lambda app: [app])
    response = await client.post("/api/apps/geary", headers=paired)
    assert await response.json() == {"message": "Geary opened"}
    assert opened == ["org.gnome.Geary"]


async def test_unlisted_program_does_not_open(client, paired, monkeypatch):
    monkeypatch.setattr(apps, "launch", None)
    assert (await client.post("/api/apps/gnome-terminal", headers=paired)).status == 404


async def test_launch_failure_returns_an_error_without_details(client, paired, monkeypatch):
    async def fail(app):
        raise LaunchError("secret detail")

    monkeypatch.setattr(apps, "launch", fail)
    response = await client.post("/api/apps/geary", headers=paired)
    assert response.status == 502
    assert await response.text() == "Could not open Geary."


async def test_only_known_media_commands_are_forwarded(client, paired, services):
    assert (await client.post("/api/media/play_pause", headers=paired)).status == 200
    assert (await client.post("/api/media/Quit", headers=paired)).status == 404
    assert services.media.calls == ["play_pause"]


async def test_error_when_spotify_does_not_respond(client, paired, services):
    services.media.fails = True
    assert (await client.post("/api/media/next", headers=paired)).status == 502


async def test_volume_must_be_a_number_between_0_and_1(client, paired, services):
    url = "/api/media/volume"
    assert (await client.post(url, headers=paired, json={"volume": 0.4})).status == 200
    for bad in (-0.1, 1.1, True, "1", None):
        assert (await client.post(url, headers=paired, json={"volume": bad})).status == 400
    assert services.media.calls == [0.4]


async def test_cover_is_served_when_there_is_one(client, paired, services):
    assert (await client.get("/api/art", headers=paired)).status == 404
    services.media.picture = (b"image", "image/jpeg")
    response = await client.get("/api/art", headers=paired)
    assert response.content_type == "image/jpeg"
    assert await response.read() == b"image"


async def test_time_is_the_local_time_of_the_computer(client, local, paired):
    assert (await client.get("/api/time", headers=local)).status == 401
    data = await (await client.get("/api/time", headers=paired)).json()
    shown = datetime.fromtimestamp(data["local"] / 1000, UTC).replace(tzinfo=None)
    assert abs((shown - datetime.now()).total_seconds()) < 5  # noqa: DTZ005
