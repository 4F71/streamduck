import json

import pytest

from streamduck import apps
from streamduck.apps import APPS, AppSwitch
from streamduck.catalog import MAX_EXTRA, Catalog, installed
from streamduck.layout import TOOLS, Layout, pick


def write_entry(folder, name, **fields):
    lines = {"Type": "Application", "Name": name, **fields}
    body = "".join(f"{key}={value}\n" for key, value in lines.items())
    (folder / f"{name}.desktop").write_text(f"[Desktop Entry]\n{body}")


def test_only_programs_shown_in_the_menu_are_found(tmp_path, monkeypatch):
    monkeypatch.setenv("LANG", "tr_TR.UTF-8")  # The localized name must win over the plain one.
    write_entry(tmp_path, "calculator", **{"Name[tr]": "Hesap Makinesi", "Exec": "x %U"})
    write_entry(tmp_path, "hidden", NoDisplay="true")
    write_entry(tmp_path, "link", Type="Link")
    write_entry(tmp_path, "-dangerous")
    (tmp_path / "broken.desktop").write_text("nonsense")
    assert installed([tmp_path]) == {"calculator": "Hesap Makinesi"}


def test_program_can_be_added_and_removed(tmp_path):
    catalog = Catalog(tmp_path / "p.json")
    catalog.add("vlc", "VLC")
    assert catalog.apps()["vlc"].desktop_id == "vlc"
    catalog.remove("vlc")
    assert catalog.apps() == APPS
    for number in range(MAX_EXTRA):
        catalog.add(f"p{number}", "P")
    with pytest.raises(ValueError, match="up to"):
        catalog.add("extra", "Extra")


def test_removed_program_is_replaced_by_a_default():
    assert pick(["e", "gone", "a", "a"], list("abcdef"), 5) == ["e", "a", "b", "c", "d"]
    assert pick(None, list("abcdef"), 5) == list("abcde")


async def test_there_are_five_shortcuts_and_no_clock(client, paired):
    layout = await (await client.get("/api/layout", headers=paired)).json()
    assert layout["tools"] == ["github", "workspace", "activity", "notices", "terminal"]
    assert "clock" not in [tool["id"] for tool in layout["all_tools"]]


def test_clock_is_dropped_from_old_six_shortcut_layout(tmp_path):
    path = tmp_path / "layout.json"
    old = ["terminal", "words", "clock", "github", "activity", "notices"]
    path.write_text(json.dumps({"tools": old}))
    layout = Layout(path, Catalog(tmp_path / "p.json")).read()
    assert layout["tools"] == ["terminal", "words", "github", "activity", "notices"]


async def test_layout_is_saved_and_invalid_ones_are_rejected(client, paired, services):
    services.catalog.add("vlc", "VLC")
    good = {
        "tools": ["words", "github", "workspace", "activity", "terminal"],
        "apps": ["vlc", "calculator", "firefox", "text-editor", "geary"],
        "mirrored": True,
    }
    response = await client.post("/api/layout", headers=paired, json=good)
    assert response.status == 200
    saved = await (await client.get("/api/layout", headers=paired)).json()
    assert {key: saved[key] for key in good} == good
    bad = [
        {**good, "apps": ["gnome-terminal", *good["apps"][1:]]},
        {**good, "apps": ["calculator"] * 5},
        {**good, "apps": [["calculator"], *good["apps"][1:]]},
        {**good, "tools": list(TOOLS)},
        {**good, "tools": good["tools"][:4]},
        {**good, "mirrored": 1},
    ]
    for body in bad:
        assert (await client.post("/api/layout", headers=paired, json=body)).status == 400


async def test_added_program_opens_on_every_tap_and_never_closes(tmp_path, monkeypatch):
    launched = []

    async def launch(app):
        launched.append(app.name)

    async def fail(app):
        raise AssertionError("should not be closed")

    monkeypatch.setattr(apps, "launch", launch)
    monkeypatch.setattr(apps, "quit_app", fail)
    catalog = Catalog(tmp_path / "p.json")
    catalog.add("vlc", "VLC")
    switch, app = AppSwitch(), catalog.apps()["vlc"]
    for _ in range(2):
        assert await switch.toggle("vlc", app) == "VLC opened"
    assert launched == ["VLC", "VLC"]
