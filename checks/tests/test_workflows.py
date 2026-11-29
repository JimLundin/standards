import json

from checks.core.workflows import run
from tests.helpers import assert_findings_name_the_fix, entry, inputs

FINDING = json.dumps({
    "message": 'context "runner" is not allowed here',
    "filepath": ".github/workflows/ci.yml",
    "line": 7,
    "column": 14,
    "kind": "expression",
})


def test_a_finding_fails_with_its_rule_and_fix() -> None:
    outcome = run((), inputs({}, f"{FINDING}\n"))
    assert outcome.status == 1
    assert outcome.lines == (
        (
            '.github/workflows/ci.yml:7:14: context "runner" is not allowed here'
            " [workflows/expression]; fix: correct the workflow as actionlint"
            " says, or, if it can't apply, a `workflows/expression` exception"
            " with its reason"
        ),
        "Found 1 issues",
    )
    assert_findings_name_the_fix(outcome)


def test_an_exception_on_the_file_and_rule_covers_the_finding() -> None:
    covering = entry(".github/workflows/*.yml", "workflows/expression")
    outcome = run((), inputs({"exceptions.toml": covering}, FINDING))
    assert outcome.lines == ("All checks passed",)
    assert outcome.status == 0


def test_an_exception_for_another_rule_leaves_the_finding() -> None:
    other = entry(".github/workflows/ci.yml", "workflows/shellcheck")
    outcome = run((), inputs({"exceptions.toml": other}, FINDING))
    assert outcome.status == 1


SHELLCHECK = json.dumps({
    "message": (
        "shellcheck reported issue in this script: SC2086:info:1:6: Double"
        " quote to prevent globbing and word splitting"
    ),
    "filepath": ".github/workflows/ci.yml",
    "line": 6,
    "column": 9,
    "kind": "shellcheck",
})


def test_a_shellcheck_exception_covers_only_its_code() -> None:
    for code, status in (("SC2086", 0), ("SC2046", 1)):
        rule = f"workflows/shellcheck/{code}"
        excepting = entry(".github/workflows/ci.yml", rule)
        found = run((), inputs({"exceptions.toml": excepting}, SHELLCHECK))
        assert found.status == status, code
