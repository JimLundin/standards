import re
lazy from pathlib import Path

import pytest
from checks.base.catalog import CORE, Family, Rule, catalog
from checks.base.values import Finding
from checks.plan.results import UnitResult
from checks.runtime.git import listed
from ordered.types import FrozenList, FrozenOrderedDict

from standards_testkit.cases import lay, ran
from standards_testkit.catalogued import (
    Case,
    Found,
    Ran,
    gaps,
    misnamed,
    own,
    uncovered,
)
from standards_testkit.helpers import Gated
from standards_testkit.worktrees import repository, tracked, write

SHELL = Rule("shell", "Shell functions stay simple.")
STRUCTURE = Family("structure", "A function stays small.", re.compile(r"STR\d"))
OTHER = Family("ruff", "Code passes ruff.", re.compile(r".*"))
RULES = catalog("python", (SHELL, STRUCTURE, OTHER))
FAILING = Case(
    "shell", "shell", findings=FrozenList((Found("shell", "a.py", 1),))
)
PASSING = Case("shell", "shell")
CALLS = "calls"


def result(unit: str, status: str, *findings: Finding) -> UnitResult:
    return UnitResult(
        "python",
        "check",
        unit,
        ".",
        None,
        "failed" if status == "failed" else "passed",
        None,
        None,
        None,
        None,
        FrozenList(findings),
    )


def test_a_case_with_findings_is_named_failing_and_expects_them() -> None:
    assert FAILING.name == "shell-fails"
    assert FAILING.expected == Ran(FrozenList(("failed",)), FAILING.findings)


def test_a_case_without_findings_is_named_passing_and_expects_none() -> None:
    assert PASSING.name == "shell-passes"
    assert PASSING.expected == Ran(FrozenList(("passed",)))
    assert PASSING.files == {}


def test_a_catalogs_own_entries_leave_out_the_cores() -> None:
    assert CORE
    assert own(RULES) == (SHELL, STRUCTURE, OTHER)


def test_an_entry_with_both_cases_is_covered() -> None:
    assert uncovered(RULES, (SHELL,), (FAILING, PASSING)) == ()


def test_an_entry_is_named_for_each_case_it_lacks() -> None:
    assert uncovered(RULES, (SHELL, STRUCTURE), (FAILING,)) == (
        "`shell` has no passing case",
        "`structure` has no failing case",
        "`structure` has no passing case",
    )
    assert uncovered(RULES, (SHELL,), (PASSING,)) == (
        "`shell` has no failing case",
    )


def test_a_case_counts_for_the_first_entry_that_accepts_its_rule() -> None:
    cases = (
        Case("STR1", "structure", findings=FrozenList((Found("STR1"),))),
        Case("STR1", "structure"),
    )
    assert uncovered(RULES, (STRUCTURE, OTHER), cases) == (
        "`ruff` has no failing case",
        "`ruff` has no passing case",
    )


def test_a_failing_case_expects_a_finding_of_its_own_rule() -> None:
    other = Case("shell", "shell", findings=FrozenList((Found("F401"),)))
    both = Case(
        "shell", "shell", findings=FrozenList((Found("F401"), Found("shell")))
    )
    assert misnamed((FAILING, PASSING, other, both)) == (
        "`shell-fails` expects no finding of `shell`",
    )


def test_the_gaps_are_the_uncovered_entries_then_the_misnamed_cases() -> None:
    other = Case("shell", "shell", findings=FrozenList((Found("F401"),)))
    assert gaps(RULES, (SHELL,), (other,)) == (
        "`shell` has no passing case",
        "`shell-fails` expects no finding of `shell`",
    )


@pytest.fixture
def example(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    work = repository(tmp_path, monkeypatch)
    write(work, {"pyproject.toml": "[project]\n", "src/a.py": "A = 1\n"})
    tracked(work)
    write(work, {"untracked.py": "B = 2\n"})
    return work


def test_laying_a_case_tracks_the_examples_files_under_the_cases(
    example: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = repository(tmp_path / "laid", monkeypatch)
    case = Case(
        "shell",
        "shell",
        FrozenOrderedDict({"src/a.py": "A = 3\n", "src/b.py": "C = 4\n"}),
    )

    lay(example, case, project)

    assert listed(str(project)) == ("pyproject.toml", "src/a.py", "src/b.py")
    assert (project / "pyproject.toml").read_text() == "[project]\n"
    assert (project / "src/a.py").read_text() == "A = 3\n"
    assert (project / "src/b.py").read_text() == "C = 4\n"


def test_running_a_case_gates_its_unit_at_commit_and_keeps_its_findings(
    example: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = repository(tmp_path / "laid", monkeypatch)
    calls = tmp_path / CALLS

    def gate(folder: Path, tier: str, flag: str) -> Gated:
        write(tmp_path, {CALLS: f"{folder} {tier} {flag}"})
        return Gated(
            1,
            FrozenList((
                result("lint", "failed", Finding("F401", "unused", "a.py", 2)),
                result(
                    "shell",
                    "failed",
                    Finding("shell", "too many decisions", "src/a.py", 1),
                    Finding("shell", "too large a share"),
                ),
            )),
            "",
        )

    found = ran(FAILING, example, project, gate)

    assert calls.read_text() == f"{project} commit --checks=shell"
    assert listed(str(project)) == ("pyproject.toml", "src/a.py")
    assert found == Ran(
        FrozenList(("failed",)),
        FrozenList((Found("shell", "src/a.py", 1), Found("shell"))),
    )


def test_a_case_gates_its_unit_at_the_tier_it_names(
    example: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = repository(tmp_path / "laid", monkeypatch)
    calls = tmp_path / CALLS

    def gate(_folder: Path, tier: str, _flag: str) -> Gated:
        write(tmp_path, {CALLS: tier})
        return Gated(0, FrozenList((result("shell", "passed"),)), "")

    found = ran(Case("shell", "shell", tier="release"), example, project, gate)

    assert calls.read_text() == "release"
    assert found == Ran(FrozenList(("passed",)))


def test_a_unit_that_did_not_run_has_no_status(
    example: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = repository(tmp_path / "laid", monkeypatch)

    def gate(_folder: Path, _tier: str, _flag: str) -> Gated:
        return Gated(0, FrozenList((result("lint", "passed"),)), "")

    assert ran(PASSING, example, project, gate) == Ran(FrozenList())
