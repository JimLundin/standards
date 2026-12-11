from typing import Final

from standards_runtime.collections import FrozenList, FrozenOrderedSet
from standards_testkit.fixes import assert_lines_name_the_fix

from checks.base.ast_grep import Match
from checks.base.items import UNNAMED
from checks.plan.command_checks import ChecksDocument
from checks.plan.end_to_end import (
    E2E_RUNS,
    STARTS_OWN_PROGRAM,
    EndToEnd,
    EndToEndSuite,
    load,
    started,
    within,
)
from checks.runtime.decoder import decode_toml, optional

SUITE: Final = "tests/test_cli.py"
FILES: Final = FrozenOrderedSet((SUITE, "tests/test_rules.py"))


def loaded(text: str) -> EndToEnd:
    found = load(
        optional(decode_toml, text=text, schema=ChecksDocument), files=FILES
    )
    assert_lines_name_the_fix(found.problems)
    return found


def run(path: str, *, line: int, rule: str = STARTS_OWN_PROGRAM) -> Match:
    return Match(
        path=path,
        line=line,
        column=4,
        rule=rule,
        message="this test starts the whole program",
        item=UNNAMED,
    )


def runs(count: int, *, path: str = SUITE) -> FrozenList[Match]:
    return FrozenList(run(path, line=line) for line in range(1, count + 1))


SUITES: Final = FrozenList((EndToEndSuite(path=SUITE),))


def test_a_suite_names_one_test_file_of_the_project() -> None:
    found = loaded(f'[[e2e]]\npath = "{SUITE}"\n')
    assert found == EndToEnd(suites=SUITES, problems=FrozenList())


def test_a_suite_without_a_file_or_with_an_unknown_key_names_the_fix() -> None:
    found = loaded(
        '[[e2e]]\npath = "tests/test_gone.py"\n\n'
        '[[e2e]]\npath = "../tests/test_cli.py"\n\n'
        "[[e2e]]\n\n"
        f'[[e2e]]\npath = "{SUITE}"\nruns = 9\n'
    )
    assert found.suites == ()
    assert [problem.split(" ", 3)[2] for problem in found.problems] == [
        "1",
        "2",
        "3",
        "4",
    ]
    assert "unknown keys: runs" in found.problems[3]


def test_a_project_without_checks_toml_declares_no_suite() -> None:
    assert loaded("") == EndToEnd(suites=FrozenList(), problems=FrozenList())


def test_a_part_sees_the_suites_in_its_folder_from_its_own_root() -> None:
    found = EndToEnd(
        suites=FrozenList((
            EndToEndSuite(path="packages/web/tests/test_cli.py"),
            EndToEndSuite(path="tests/test_root.py"),
        )),
        problems=FrozenList(),
    )
    assert within(found, prefix="packages/web/") == SUITES


def test_a_suite_starts_the_program_up_to_the_cap() -> None:
    assert started(runs(E2E_RUNS), suites=SUITES) == ()


def test_a_suite_past_the_cap_is_reported_once_naming_it() -> None:
    (found,) = started(runs(E2E_RUNS + 1), suites=SUITES)
    assert found.line == E2E_RUNS + 1
    assert f"{E2E_RUNS + 1} times" in found.message
    assert f"cap of {E2E_RUNS}" in found.message


def test_runs_outside_a_suite_and_other_rules_are_kept() -> None:
    other = run(SUITE, line=3, rule="assert-meaningful")
    outside = runs(1, path="tests/test_rules.py")
    assert started((*outside, other), suites=SUITES) == (*outside, other)
