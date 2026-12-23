import subprocess

import pytest

from streamduck.git_local import GitError, LocalGit, explain, find_clones, is_secret

REPOSITORY = "Owner/Repo"


def git(path, *arguments):
    command = ["git", "-C", str(path), *arguments]
    result = subprocess.run(command, check=True, capture_output=True, text=True)  # noqa: S603
    return result.stdout.strip()


@pytest.fixture
def clone(tmp_path, monkeypatch):
    """A clone with a GitHub URL whose pushes go to a local bare repository."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    bare, work = tmp_path / "remote.git", tmp_path / "root/repo"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(bare))
    git(tmp_path, "init", "-q", "-b", "main", str(work))
    url = "https://github.com/owner/repo.git"
    for name, value in (
        ("user.name", "Test"),
        ("user.email", "test@example.com"),
        (f"url.{bare}.insteadOf", url),
        ("commit.gpgsign", "false"),
    ):
        git(work, "config", name, value)
    git(work, "remote", "add", "origin", url)
    (work / "a.txt").write_text("1")
    git(work, "add", "a.txt")
    git(work, "commit", "-qm", "first")
    return work


@pytest.fixture
def local(clone):
    return LocalGit(clone.parent)


def test_clones_are_found_by_any_github_url_format(tmp_path):
    for name, url in {
        "a": "git@github.com:K/a.git",
        "b": "https://github.com/K/b",
        "c": "https://x.com/K/c",
    }.items():
        (tmp_path / name / ".git").mkdir(parents=True)
        (tmp_path / name / ".git/config").write_text(f'[remote "origin"]\n\turl = {url}\n')
    assert set(find_clones(tmp_path)) == {"k/a", "k/b"}


@pytest.mark.parametrize(
    "path",
    [".env", "a/.env.local", "x.pem", "production.env", ".npmrc", "id_rsa", "debug.keystore"],
)
def test_secret_file_is_recognized(path):
    assert is_secret(path)


@pytest.mark.parametrize("path", [".env.example", "env.py", "docs/key.md"])
def test_ordinary_file_is_not_secret(path):
    assert not is_secret(path)


async def test_stage_commit_and_push(clone, local):
    (clone / "a.txt").write_text("2")
    # git quotes and escapes non-ASCII names unless -z is used.
    (clone / "new file ş.txt").write_text("x")
    (clone / "new").mkdir()
    (clone / "new/.env").write_text("SECRET=1")
    assert await local.run(REPOSITORY, "stage", {}) == "2 file(s) staged, 1 secret file(s) skipped"
    await local.run(REPOSITORY, "commit", {"message": "feat: two files"})
    status = await local.status(REPOSITORY)
    assert [item["path"] for item in status["files"]] == ["new/.env"]
    assert status["upstream"] == ""
    await local.run(REPOSITORY, "push", {})
    assert git(clone.parents[1] / "remote.git", "log", "-1", "--format=%s", "main") == (
        "feat: two files"
    )
    assert (await local.status(REPOSITORY))["upstream"] == "origin/main"
    assert await local.run(REPOSITORY, "pull", {}) == "Already up to date"


async def test_single_file_is_staged_and_unstaged(clone, local):
    (clone / "a.txt").write_text("2")
    (clone / "b.txt").write_text("2")
    await local.run(REPOSITORY, "stage", {"path": "b.txt"})
    staged = [i["path"] for i in (await local.status(REPOSITORY))["files"] if i["staged"]]
    assert staged == ["b.txt"]
    await local.run(REPOSITORY, "unstage", {"path": "b.txt"})
    assert not any(i["staged"] for i in (await local.status(REPOSITORY))["files"])
    assert (clone / "b.txt").exists()


@pytest.mark.parametrize("path", ["../outside", ":/", "--all", 5])
async def test_path_not_listed_by_git_is_not_staged(clone, local, path):
    (clone / "a.txt").write_text("2")
    with pytest.raises(GitError):
        await local.run(REPOSITORY, "stage", {"path": path})


async def test_manually_staged_secret_file_is_not_committed(clone, local):
    (clone / ".env").write_text("SECRET=1")
    git(clone, "add", ".env")
    with pytest.raises(GitError, match="secret file is staged"):
        await local.run(REPOSITORY, "commit", {"message": "x"})


@pytest.mark.parametrize("data", [{}, {"message": " "}, {"message": 3}])
async def test_empty_message_is_rejected(local, data):
    with pytest.raises(GitError):
        await local.run(REPOSITORY, "commit", data)


async def test_branch_switches_and_options_cannot_be_injected(clone, local):
    git(clone, "branch", "feat/x")
    await local.run(REPOSITORY, "switch", {"branch": "feat/x"})
    assert (await local.status(REPOSITORY))["branch"] == "feat/x"
    for name in ("--discard-changes", "-", "a..b", None):
        with pytest.raises(GitError):
            await local.run(REPOSITORY, "switch", {"branch": name})


async def test_branch_that_exists_only_on_github_can_be_switched_to(clone, local):
    await local.run(REPOSITORY, "push", {})
    git(clone.parents[1] / "remote.git", "branch", "feat/remote", "main")
    await local.run(REPOSITORY, "switch", {"branch": "feat/remote"})
    status = await local.status(REPOSITORY)
    assert (status["branch"], status["upstream"]) == ("feat/remote", "origin/feat/remote")


async def test_push_without_new_commits_does_not_claim_success(clone, local):
    assert await local.run(REPOSITORY, "push", {}) == "main pushed"
    assert await local.run(REPOSITORY, "push", {}) == "Nothing to push"


async def test_push_from_behind_asks_for_a_pull_first(clone, local):
    await local.run(REPOSITORY, "push", {})
    git(clone, "commit", "-q", "--allow-empty", "-m", "remote change")
    git(clone, "push", "-q", "origin", "main")
    git(clone, "reset", "-q", "--hard", "HEAD~1")
    git(clone, "commit", "-q", "--allow-empty", "-m", "local change")
    with pytest.raises(GitError, match="Pull first"):
        await local.run(REPOSITORY, "push", {})


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("error: Your local changes\n\ta.txt\nAborting", "error: Your local changes"),
        ("git@github.com: Denied\nfatal: Could not read\n\nPlease check", "fatal: Could not read"),
        (
            "!\tmain:main\t[remote rejected]\nremote: error: GH006: Protected\nerror: failed",
            "remote: error: GH006: Protected",
        ),
        ("first line\nlast line", "last line"),
        ("", "git reported an error."),
    ],
)
def test_reason_is_picked_from_git_errors(text, message):
    assert explain(text) == message


async def test_unknown_action_and_repository_are_rejected(local):
    with pytest.raises(GitError):
        await local.run(REPOSITORY, "reset", {})
    with pytest.raises(GitError):
        await local.status("other/repo")


async def test_pending_work_is_counted(clone, local):
    (clone / "b.txt").write_text("x")
    assert await local.pending() == {"owner/repo": {"changes": 1, "ahead": 0, "branch": "main"}}
