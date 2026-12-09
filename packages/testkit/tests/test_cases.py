from re import compile as regex
from typing import Final
lazy from collections.abc import Mapping
lazy from pathlib import Path

import pytest
from checks.base.catalog import CORE, Family, Rule, catalog
from checks.base.values import Finding, Outcome
from standards_runtime.ordered import FrozenList, FrozenOrderedDict

from standards_testkit.cases import example_files, ran
from standards_testkit.catalogued import (
    Case,
    Found,
    Ran,
    gaps,
    misnamed,
    own,
    uncovered,
)
from standards_testkit.recorded import overlaid
from standards_testkit.worktrees import repository, tracked, write

SHELL: Final = Rule("shell", "Shell functions stay simple.")
STRUCTURE: Final = Family(
    "structure", "A function stays small.", regex(r"STR\d")
)
OTHER: Final = Family("ruff", "Code passes ruff.", regex(r".*"))
RULES: Final = catalog("python", entries=(SHELL, STRUCTURE, OTHER))
FAILING: Final = Case(
    "shell", "shell", findings=FrozenList((Found("shell", "a.py", 1),))
)
PASSING: Final = Case("shell", "shell")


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
    assert uncovered(RULES, entries=(SHELL,), cases=(FAILING, PASSING)) == ()


def test_an_entry_is_named_for_each_case_it_lacks() -> None:
    assert uncovered(RULES, entries=(SHELL, STRUCTURE), cases=(FAILING,)) == (
        "`shell` has no passing case",
        "`structure` has no failing case",
        "`structure` has no passing case",
    )
    assert uncovered(RULES, entries=(SHELL,), cases=(PASSING,)) == (
        "`shell` has no failing case",
    )


def test_a_case_counts_for_the_first_entry_that_accepts_its_rule() -> None:
    cases = (
        Case("STR1", "structure", findings=FrozenList((Found("STR1"),))),
        Case("STR1", "structure"),
    )
    assert uncovered(RULES, entries=(STRUCTURE, OTHER), cases=cases) == (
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
    assert gaps(RULES, entries=(SHELL,), cases=(other,)) == (
        "`shell` has no passing case",
        "`shell-fails` expects no finding of `shell`",
    )


@pytest.fixture
def example(tmp_path: Path) -> Path:
    work = repository(tmp_path)
    write(work, files={"pyproject.toml": "[project]\n", "src/a.py": "A = 1\n"})
    tracked(work)
    write(work, files={"untracked.py": "B = 2\n"})
    return work


def test_an_example_in_a_folder_of_its_repository_lists_its_own_files(
    example: Path,
) -> None:
    write(
        example, files={"inner/tool.py": "C = 3\n", "inner/sub/b.py": "D = 4\n"}
    )
    tracked(example)

    assert example_files(example / "inner") == {
        "tool.py": "C = 3\n",
        "sub/b.py": "D = 4\n",
    }


def test_a_folder_outside_a_repository_has_no_example_files(
    tmp_path: Path,
) -> None:
    assert example_files(tmp_path) == {}


def test_running_a_case_judges_its_project_and_keeps_its_findings() -> None:
    project = FrozenOrderedDict({"src/a.py": "A = 1\n"})
    seen: list[tuple[Case, Mapping[str, str]]] = []

    def judge(case: Case, given: Mapping[str, str]) -> Outcome:
        seen.append((case, given))
        return Outcome(
            status=1,
            findings=FrozenList((
                Finding("shell", "too many decisions", "src/a.py", 1),
                Finding("shell", "too large a share"),
            )),
        )

    found = ran(FAILING, project=project, judge=judge)

    assert seen == [(FAILING, project)]
    assert found == Ran(
        FrozenList(("failed",)),
        FrozenList((Found("shell", "src/a.py", 1), Found("shell"))),
    )


def test_a_case_whose_judge_passes_has_passed() -> None:
    found = ran(
        PASSING,
        project=FrozenOrderedDict(),
        judge=lambda _case, _given: Outcome(),
    )

    assert found == Ran(FrozenList(("passed",)))


def test_a_case_removes_its_removed_files_from_the_baseline() -> None:
    case = Case(
        "shell",
        "shell",
        FrozenOrderedDict({"b.py": "B = 2\n"}),
        removed=FrozenList(("a.py",)),
    )

    baseline = {"a.py": "A = 1\n", "c.py": "C = 3\n"}

    assert overlaid(baseline, files=case.files, removed=case.removed) == {
        "c.py": "C = 3\n",
        "b.py": "B = 2\n",
    }
