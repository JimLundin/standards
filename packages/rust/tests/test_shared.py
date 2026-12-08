from dataclasses import replace
from functools import partial
from pathlib import Path

import pytest
from checks.base.values import Verdict
from checks.gates.shared import policed, repository_units
from checks.plan.declaration import Command, Context
from checks.plan.units import pins_of
from checks.runtime.git import worktree
from ordered.types import FrozenList
from standards_testkit.fixes import assert_names_the_fix
from standards_testkit.helpers import STANDARDS
from standards_testkit.worktrees import repository, tracked, write
lazy from checks.plan.declaration import Unit

from standards_rust.gates import rust as rust_gate
from tests.texts import KINDS

PINS = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))


PASSED = "All checks passed\n"


PROBE = "ab12"


TAG = f"[DEBUG-{PROBE}]"


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return repository(tmp_path, monkeypatch)


def exceptions(given: Context) -> Unit:
    policy = partial(policed, rust_gate.STANDARD_POLICY, KINDS)
    first, *_ = repository_units(given, policy)
    return first


def context(project: Path, logs: Path | None = None) -> Context:
    beside = project.parent / "logs"
    kept = logs or (
        beside if beside.is_dir() else project.parent.parent / "logs"
    )
    return Context(
        str(project), str(STANDARDS), PINS, worktree(str(project)), str(kept)
    )


def ran(unit: Unit, given: Context) -> Verdict:
    match unit.run:
        case Command():
            raise AssertionError(unit.check)
        case Verdict() as verdict:
            return verdict
        case step:
            return step(given, FrozenList())


def log(given: Context, check: str) -> str:
    return Path(given.logs, f"{check}.log").read_text(encoding="utf-8")


def test_exceptions_reports_a_tracked_file_git_ignores(root: Path) -> None:
    write(root, {"part/kept.log": "", "other/kept.log": ""})
    tracked(root)
    write(root, {".gitignore": "*.log\n"})
    given = context(root / "part")
    assert ran(exceptions(given), given) == Verdict("failed")
    finding, summary = log(given, "exceptions").splitlines()
    assert finding.startswith("kept.log: git ignores this tracked file")
    assert_names_the_fix(finding)
    assert summary == "Found 1 issues"


def test_exceptions_runs_out_of_git(tmp_path: Path) -> None:
    (tmp_path / "logs").mkdir()
    write(tmp_path / "work", {"app.rs": f"const VALUE: u8 = 1; // {TAG}\n"})
    given = replace(context(tmp_path / "work"), snapshot=None)
    assert ran(exceptions(given), given) == Verdict("passed")
    assert log(given, "exceptions") == PASSED
