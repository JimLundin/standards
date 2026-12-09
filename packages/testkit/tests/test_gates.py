import os
from pathlib import Path
from typing import Final

import pytest
from checks.base.values import Verdict
from checks.plan.declaration import Command, Context, Unit
from checks.plan.tools import Tool
from checks.runtime.git import worktree
from checks.runtime.pins import installed, read_pins
from checks.runtime.process import run
from ordered.types import FrozenList

from standards_testkit.gates import (
    PINS,
    at_pins,
    calls,
    context,
    entered,
    log,
    printing,
    recorded,
    stubbed,
)
from standards_testkit.helpers import STANDARDS
from standards_testkit.verdicts import ran
from standards_testkit.worktrees import repository, write

STUB: Final = "#!/bin/sh\necho stub\n"


@pytest.fixture
def work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return repository(tmp_path, monkeypatch)


def selected(given: Context, chosen: FrozenList[str]) -> Verdict:
    return Verdict("passed", f"{given.project} {','.join(chosen)}")


def test_entering_a_repository_makes_it_the_working_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    work = entered(tmp_path, monkeypatch)
    assert work == tmp_path / "work"
    assert Path.cwd() == work
    assert (work / ".git").is_dir()


def test_stubs_are_executables_the_path_finds_first(
    work: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = stubbed(work, monkeypatch, {"tool": STUB, "other": STUB})
    assert folder == work.parent / "bin"
    assert os.environ.get("PATH") == f"{folder}:/usr/bin:/bin"
    for name in ("tool", "other"):
        assert (folder / name).read_text(encoding="utf-8") == STUB
        assert (folder / name).stat().st_mode & 0o777 == 0o755


def test_a_context_keeps_its_logs_beside_the_project_or_above_it(
    work: Path, tmp_path: Path
) -> None:
    given = context(work)
    assert given == Context(
        str(work),
        str(STANDARDS),
        PINS,
        worktree(str(work)),
        str(tmp_path / "logs"),
    )
    (work / "part").mkdir()
    assert context(work / "part").logs == str(tmp_path / "logs")
    assert context(work, tmp_path / "kept").logs == str(tmp_path / "kept")


def test_running_a_unit_returns_its_verdict_or_runs_its_step(
    work: Path,
) -> None:
    given = context(work)
    skipped = Verdict("skipped", "no tool")
    assert ran(Unit("a", "project", skipped), given) == skipped
    step = Unit("b", "packages", selected)
    assert ran(step, given) == Verdict("passed", f"{work} ")
    assert ran(step, given, ("x", "y")) == Verdict("passed", f"{work} x,y")


def test_a_unit_that_runs_a_command_fails_with_its_check(work: Path) -> None:
    command = Unit("lint", "project", Command(FrozenList(("x",))))
    with pytest.raises(AssertionError, match=r"^lint$"):
        _ = ran(command, context(work))


def test_a_check_s_log_is_read_from_the_logs(work: Path) -> None:
    given = context(work)
    write(Path(given.logs), {"lint.log": "found\n"})
    assert log(given, "lint") == "found\n"


def test_recorded_lines_are_read_beside_the_project(work: Path) -> None:
    assert recorded(work, "calls") == ()
    assert calls(work) == ()
    write(work.parent, {"calls": "a\nb\n", "other": "c\n"})
    assert recorded(work, "other") == ("c",)
    assert calls(work) == ("a", "b")


def test_printing_writes_the_text_to_stderr_and_exits_with_the_status() -> None:
    done = run(*printing("it's", 3))
    assert (done.stderr, done.stdout, done.returncode) == ("it's", "", 3)
    assert run(*printing("ok")).returncode == 0


def test_at_pins_every_tool_reports_the_pinned_versions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    at_pins(monkeypatch)
    versions = read_pins(STANDARDS).versions.values()
    probed = Tool("ANY", FrozenList(("anything", "--version")), "")
    assert installed(probed.version) == " ".join(versions)
