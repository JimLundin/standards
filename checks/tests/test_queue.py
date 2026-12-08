import os
import sys
lazy from pathlib import Path

import pytest

from checks.cli import commanded_by
from checks.rules.repository.queue import (
    conflicted,
    dropped,
    landed,
    regated,
    rejected,
    settling,
)
from checks.runtime.git import IDENTITY
from checks.runtime.process import run

BRANCH = "queue/x"
URL = "https://example.test/run"
GH = f"""\
#!{sys.executable}
import os
import sys

with open(os.environ["CALLS"], "a", encoding="utf-8") as calls:
    calls.write(" ".join(sys.argv[1:]) + "\\n")
if os.environ.get("FAILING") == sys.argv[1]:
    print("gh: HTTP 403", file=sys.stderr)
    sys.exit(1)
"""
REJECT = "#!/bin/sh\nexit 1\n"


def git(directory: Path, *arguments: str) -> str:
    done = run("git", "-C", str(directory), *IDENTITY, *arguments)
    done.check_returncode()
    return done.stdout.strip()


def commit(directory: Path, name: str, text: str) -> str:
    _ = (directory / name).write_text(text, encoding="utf-8")
    _ = git(directory, "add", name)
    _ = git(directory, "commit", "-q", "-m", name)
    return git(directory, "rev-parse", "HEAD")


def head(origin: Path, branch: str) -> str:
    return git(origin, "rev-parse", f"refs/heads/{branch}")


def branches(origin: Path) -> list[str]:
    return git(origin, "branch", "--format=%(refname:short)").split()


def cloned(origin: Path, name: str, *arguments: str) -> Path:
    found = origin.parent / name
    _ = run("git", "clone", "-q", *arguments, str(origin), str(found))
    return found


@pytest.fixture
def origin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    empty = tmp_path / "gitconfig"
    _ = empty.write_text("")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    found = tmp_path / "origin.git"
    _ = run("git", "init", "-q", "--bare", "-b", "main", str(found))
    seed = cloned(found, "seed")
    _ = commit(seed, "a", "a\n")
    _ = git(seed, "push", "-q", "origin", "HEAD:refs/heads/main")
    _ = commit(seed, "b", "b\n")
    _ = git(seed, "push", "-q", "origin", f"HEAD:refs/heads/{BRANCH}")
    _ = git(seed, "reset", "-q", "--hard", "HEAD~")
    return found


@pytest.fixture
def calls(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    stub = tmp_path / "bin/gh"
    stub.parent.mkdir()
    _ = stub.write_text(GH, encoding="utf-8")
    stub.chmod(0o755)
    monkeypatch.setenv(
        "PATH", f"{stub.parent}{os.pathsep}{os.environ.get('PATH', os.defpath)}"
    )
    monkeypatch.setenv("CALLS", str(tmp_path / "calls"))
    return tmp_path / "calls"


def moved(origin: Path, name: str = "c") -> str:
    seed = origin.parent / "seed"
    _ = commit(seed, name, "main\n")
    _ = git(seed, "push", "-q", "origin", "HEAD:refs/heads/main")
    return git(seed, "rev-parse", "HEAD")


def checkout(
    origin: Path, monkeypatch: pytest.MonkeyPatch, branch: str
) -> None:
    monkeypatch.chdir(cloned(origin, "work", "-b", branch))


def reject(origin: Path) -> None:
    hook = origin / "hooks/pre-receive"
    _ = hook.write_text(REJECT, encoding="utf-8")
    hook.chmod(0o755)


def recorded(calls: Path) -> list[str]:
    return calls.read_text(encoding="utf-8").splitlines()


def settled(conclusion: str) -> int:
    return commanded_by(("queue-settle", BRANCH, conclusion, URL))


@pytest.mark.parametrize(
    ("passed", "current", "decided"),
    [
        (False, True, "drop"),
        (False, False, "drop"),
        (True, True, "land"),
        (True, False, "regate"),
    ],
)
def test_a_gated_branch_lands_only_if_it_passed_and_contains_main(
    *, passed: bool, current: bool, decided: str
) -> None:
    assert settling(passed=passed, current=current) == decided


def test_a_branch_that_contains_main_is_gated_as_pushed(
    origin: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    pushed = head(origin, BRANCH)
    checkout(origin, monkeypatch, BRANCH)
    assert commanded_by(("queue-merge", BRANCH)) == 0
    assert capsys.readouterr().out == f"commit={pushed}\n"
    assert head(origin, BRANCH) == pushed


def test_main_is_merged_into_a_branch_behind_it_and_pushed(
    origin: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    pushed, main = head(origin, BRANCH), moved(origin)
    checkout(origin, monkeypatch, BRANCH)
    assert commanded_by(("queue-merge", BRANCH)) == 0
    merge = head(origin, BRANCH)
    assert capsys.readouterr().out == f"commit={merge}\n"
    parents = git(origin, "rev-parse", f"{merge}^1", f"{merge}^2")
    assert parents.split() == [pushed, main]


def test_a_branch_that_conflicts_with_main_fails(
    origin: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    pushed = head(origin, BRANCH)
    _ = moved(origin, "b")
    checkout(origin, monkeypatch, BRANCH)
    assert commanded_by(("queue-merge", BRANCH)) == 1
    assert capsys.readouterr().err == f"{conflicted(BRANCH)}\n"
    assert head(origin, BRANCH) == pushed


def test_a_merge_origin_refuses_fails(
    origin: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _ = moved(origin)
    checkout(origin, monkeypatch, BRANCH)
    reject(origin)
    assert commanded_by(("queue-merge", BRANCH)) == 1
    assert capsys.readouterr().err == f"{rejected(BRANCH)}\n"


def test_a_passed_branch_that_contains_main_lands(
    origin: Path,
    monkeypatch: pytest.MonkeyPatch,
    calls: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    pushed = head(origin, BRANCH)
    checkout(origin, monkeypatch, "main")
    assert settled("success") == 0
    assert head(origin, "main") == pushed
    assert branches(origin) == ["main"]
    assert recorded(calls) == [
        "workflow run standards.yml --repo o/r --ref main"
    ]
    assert capsys.readouterr().out == f"{landed(BRANCH)}\n"


def test_a_passed_branch_behind_main_is_gated_again(
    origin: Path,
    monkeypatch: pytest.MonkeyPatch,
    calls: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    checkout(origin, monkeypatch, "main")
    main = moved(origin)
    assert settled("success") == 0
    assert head(origin, "main") == main
    assert branches(origin) == ["main", BRANCH]
    assert recorded(calls) == [
        f"workflow run queued.yml --repo o/r --ref {BRANCH}"
    ]
    assert capsys.readouterr().out == f"{regated(BRANCH)}\n"


def test_a_branch_main_cannot_fast_forward_to_is_gated_again(
    origin: Path, monkeypatch: pytest.MonkeyPatch, calls: Path
) -> None:
    main = head(origin, "main")
    checkout(origin, monkeypatch, "main")
    reject(origin)
    assert settled("success") == 0
    assert head(origin, "main") == main
    assert recorded(calls) == [
        f"workflow run queued.yml --repo o/r --ref {BRANCH}"
    ]


def test_a_failed_branch_is_deleted_and_reported(
    origin: Path,
    monkeypatch: pytest.MonkeyPatch,
    calls: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    main = head(origin, "main")
    checkout(origin, monkeypatch, "main")
    monkeypatch.setenv("FAILING", "pr")
    assert settled("failure") == 0
    assert head(origin, "main") == main
    assert branches(origin) == ["main"]
    assert recorded(calls) == [
        f"pr comment x --repo o/r --body {dropped(BRANCH, URL)}"
    ]
    assert capsys.readouterr().out == f"{dropped(BRANCH, URL)}\n"


def test_a_failed_dispatch_fails_the_landing(
    origin: Path,
    monkeypatch: pytest.MonkeyPatch,
    calls: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    checkout(origin, monkeypatch, "main")
    monkeypatch.setenv("FAILING", "workflow")
    assert settled("success") == 1
    assert len(recorded(calls)) == 1
    assert capsys.readouterr().err == f"{landed(BRANCH)}\ngh: HTTP 403\n"
