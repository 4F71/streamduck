import json
import time

from streamduck.activity import Journal, docker_entry, git_entries, merge
from streamduck.notices import Alert, NoticeCenter, docker_alerts, system_alerts


def system(ram=50, disk=50, temp=50):
    return {
        "ram": {"used": ram, "total": 100},
        "disk": {"free": 100 - disk, "total": 100},
        "cpu": {"temp": temp},
    }


def test_history_is_kept_in_a_file_only_the_user_can_read(tmp_path):
    path = tmp_path / "activity.json"
    Journal(path).add("app", "Geary opened")
    assert Journal(path).entries()[0]["title"] == "Geary opened"
    assert path.stat().st_mode & 0o777 == 0o600


def test_git_entries_come_from_the_reflog(tmp_path):
    logs = tmp_path / "repo/.git/logs"
    (logs / "refs/remotes/origin").mkdir(parents=True)
    line = "0 1 Some Name <a@b.c> {} +0300\t{}\n"
    (logs / "HEAD").write_text(
        line.format(100, "commit: feat: new") + line.format(101, "odd") + "broken\n"
    )
    (logs / "refs/remotes/origin/main").write_text(
        line.format(102, "update by push") + line.format(103, "fetch origin: fast-forward")
    )
    entries = merge(git_entries(tmp_path))
    assert [item["title"] for item in entries] == ["repo: Push", "repo: Commit"]
    assert "a@b.c" not in json.dumps(entries)


def test_docker_failure_is_told_apart_from_a_clean_exit():
    def event(code):
        attributes = {"name": "db", "exitCode": code}
        return {"Action": "die", "time": 5, "Actor": {"Attributes": attributes}}

    assert docker_entry(event("0"))["ok"]
    failed = docker_entry(event("1"))
    assert not failed["ok"]
    assert docker_alerts([failed])[0].at == 5
    assert docker_entry({"Action": "exec_start"}) is None


def test_threshold_alert_is_not_repeated_while_hovering_at_the_limit(tmp_path):
    center = NoticeCenter(tmp_path / "notices.json")
    for ram in (91, 92, 88, 91):
        center.update(system_alerts(system(ram=ram), center.active))
    assert center.state()["unread"] == 1
    center.update(system_alerts(system(ram=60), center.active))
    center.update(system_alerts(system(ram=95), center.active))
    assert center.state()["unread"] == 2


def test_unreadable_temperature_raises_no_alert():
    assert system_alerts(system(temp=None), set()) == []


def test_event_is_not_repeated_after_a_source_outage_or_restart(tmp_path):
    path = tmp_path / "notices.json"
    event = Alert("check:1", "Actions", at=time.time())
    NoticeCenter(path).update([event])
    center = NoticeCenter(path)
    center.update([])
    center.update([event])
    assert len(center.state()["items"]) == 1
    center.clear()
    center.update([event])
    assert center.state()["items"] == []
