from functools import partial
from pathlib import Path

import pytest
from checks.base.values import Verdict
from checks.gates.shared import policed, repository_units
from checks.plan.declaration import Command, Context
from checks.plan.units import pins_of
from checks.runtime.git import worktree
from ordered.types import FrozenList
from standards_testkit.helpers import STANDARDS, entry
from standards_testkit.worktrees import repository, write
lazy from checks.plan.declaration import Unit

from standards_python.gates import python as python_gate
from tests.texts import KINDS

PINS = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))


PASSED = "All checks passed\n"


PROBE = "ab12"


TAG = f"[DEBUG-{PROBE}]"


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return repository(tmp_path, monkeypatch)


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


def exceptions(given: Context) -> Unit:
    policy = partial(policed, python_gate.STANDARD_POLICY, KINDS)
    first, *_ = repository_units(given, policy)
    return first


def log(given: Context, check: str) -> str:
    return Path(given.logs, f"{check}.log").read_text(encoding="utf-8")


def test_exceptions_passes_a_project_that_keeps_the_policy(
    tmp_path: Path,
) -> None:
    given = context(STANDARDS / "python/ordered", tmp_path)
    unit = exceptions(given)
    assert (unit.check, unit.tier, unit.last, unit.scope) == (
        "exceptions",
        "commit",
        "release",
        "project",
    )
    assert (unit.tools, unit.version, unit.paths) == ((), None, ())
    assert ran(unit, given) == Verdict("passed")
    assert log(given, "exceptions") == PASSED


def test_exceptions_reads_the_sources_and_the_exceptions_of_the_project(
    root: Path,
) -> None:
    write(
        root,
        {
            "app.py": f"VALUE = 1  # {TAG}\n",
            "exceptions.toml": entry("gone.py", "comment"),
        },
    )
    given = context(root)
    assert ran(exceptions(given), given).status == "failed"
    found = log(given, "exceptions")
    assert "app.py:1: " in found
    assert "exceptions.toml (gone.py, comment)" in found


def test_exceptions_reports_a_file_it_cannot_decode(root: Path) -> None:
    write(root, {"pyproject.toml": "[tool\n"})
    given = context(root)
    assert ran(exceptions(given), given) == Verdict("failed")
    (line,) = log(given, "exceptions").splitlines()
    assert line.startswith("exceptions: ")


def test_exceptions_reports_a_source_that_is_not_utf8(root: Path) -> None:
    _ = (root / "app.py").write_bytes(b'VALUE = "\xe9"\n')
    given = context(root)
    assert ran(exceptions(given), given) == Verdict("failed")
    (line,) = log(given, "exceptions").splitlines()
    assert line.startswith("exceptions: app.py is not UTF-8: ")
