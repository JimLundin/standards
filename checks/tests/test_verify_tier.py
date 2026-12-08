import sys
lazy from pathlib import Path

import pytest
from ordered.types import FrozenList
from standards_testkit.worktrees import repository, write

from checks.cli import commanded_by
from checks.plan.declaration import Command, Unit
from checks.runtime.git import git
from tests.test_gate import declare, register

PASSING = Command(FrozenList((sys.executable, "-c", "pass")))
LINT = Unit("lint", "commit", "project", PASSING)
TEST = Unit("test", "step", "project", PASSING)


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    work = repository(tmp_path, monkeypatch)
    write(work, {"app.py": "VALUE = 1\n"})
    _ = git(str(work), "add", "-A")
    _ = git(str(work), "commit", "-q", "-m", "fixture")
    monkeypatch.chdir(work)
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "github-output"))
    monkeypatch.delenv("CI", raising=False)
    register(monkeypatch)
    return work


def head(checkout: Path) -> str:
    return git(str(checkout), "rev-parse", "HEAD").stdout.strip()


def output(checkout: Path) -> str:
    found = checkout.parent / "github-output"
    return found.read_text(encoding="utf-8") if found.exists() else ""


def verify(checkout: Path, *given: str) -> int:
    commit = ("--commit", head(checkout))
    return commanded_by(("verify-tier", "rust", *given, *commit))


def test_a_proven_plan_reports_nothing_missing(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    declare(monkeypatch)
    assert verify(checkout, "commit") == 0
    assert output(checkout) == "missing=false\nchecks=\nsuites=\n"


def test_a_missing_plan_names_the_checks_to_run(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    declare(monkeypatch, LINT, TEST)
    assert verify(checkout, "commit") == 0
    assert output(checkout) == "missing=true\nchecks=lint\nsuites=\n"


def test_a_missing_plan_fails_when_passes_are_required(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    declare(monkeypatch, LINT)
    assert verify(checkout, "commit", "--require-passes", "true") == 1
    assert not output(checkout)


def test_the_gate_verifies_the_tier_in_the_project(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    declare(monkeypatch, LINT, TEST)
    write(checkout, {"part/app.py": ""})
    _ = git(str(checkout), "add", "-A")
    _ = git(str(checkout), "commit", "-q", "-m", "part")
    assert verify(checkout, "step", "part") == 0
    assert output(checkout) == "missing=true\nchecks=lint,test\nsuites=\n"
    assert Path.cwd() == checkout / "part"


def test_a_recorded_pass_is_proven(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    declare(monkeypatch, LINT)
    assert commanded_by(("gate", "rust", "commit")) == 0
    monkeypatch.chdir(checkout)
    assert verify(checkout, "commit", "--require-passes", "true") == 0
    assert output(checkout) == "missing=false\nchecks=\nsuites=\n"


def test_a_checkout_that_is_not_the_commit_runs_no_gate(
    checkout: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    asked = ("verify-tier", "rust", "commit", "--commit", "1" * 40)
    assert commanded_by(asked) == 2
    told = capsys.readouterr().err
    assert told == (
        f"::error::Expected a clean checkout of {'1' * 40},"
        f" found {head(checkout)}\n"
    )
    assert not output(checkout)


def test_a_checkout_with_changes_runs_no_gate(
    checkout: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(checkout, {"untracked.py": ""})
    assert verify(checkout, "commit") == 2
    assert f"found {head(checkout)}" in capsys.readouterr().err
    assert not output(checkout)


@pytest.mark.usefixtures("checkout")
@pytest.mark.parametrize(
    "given",
    [
        ("rust", "nightly", "--commit", "1" * 40),
        ("rust", "commit"),
        ("rust", "commit", "--commit", "1" * 40, "--require-passes", "yes"),
    ],
)
def test_an_unknown_tier_or_a_missing_commit_is_refused(
    given: FrozenList[str],
) -> None:
    with pytest.raises(SystemExit) as refused:
        _ = commanded_by(("verify-tier", *given))
    assert refused.value.code == 2


def test_a_plan_the_gate_could_not_make_ends_with_its_status(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    declare(monkeypatch, LINT)
    absent = str(checkout.parent / "absent.git")
    _ = git(str(checkout), "remote", "add", "origin", absent)
    assert verify(checkout, "commit") == 2
    assert not output(checkout)
