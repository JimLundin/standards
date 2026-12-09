from pathlib import Path
lazy from collections.abc import Sequence

import pytest
from checks.base.values import Verdict
from checks.plan.declaration import Command, Context, Finished, Invocation, Unit
from checks.plan.tools import Tool
from checks.runtime.git import worktree
from checks.runtime.pins import installed, read_pins
from ordered.types import FrozenList

from standards_testkit.gates import (
    PINS,
    calls,
    context,
    faked,
    log,
    printed,
    recorded,
    shell,
)
from standards_testkit.helpers import STANDARDS
from standards_testkit.verdicts import ran
from standards_testkit.worktrees import repository, write


@pytest.fixture
def work(tmp_path: Path) -> Path:
    return repository(tmp_path)


def selected(given: Context, chosen: Sequence[str]) -> Verdict:
    return Verdict("passed", f"{given.project} {','.join(chosen)}")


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


def test_printed_answers_with_the_text_on_stderr_and_the_status() -> None:
    done = printed("it's", 3)(Invocation(FrozenList(("x",)), "/", PINS))
    assert done == Finished(3, b"", b"it's")


def test_faked_tools_locate_every_program_but_the_missing() -> None:
    tools = faked(printed(), "gone")
    assert tools.locate("here", {}) == "here"
    assert tools.locate("gone", {}) is None


def test_at_pins_every_tool_reports_the_pinned_versions(tmp_path: Path) -> None:
    versions = read_pins(STANDARDS).versions.values()
    probed = Tool("ANY", FrozenList(("anything", "--version")), "")
    assert installed(shell(tmp_path), probed.version) == " ".join(versions)
