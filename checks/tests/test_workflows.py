import json
lazy from collections.abc import Sequence

import pytest

from checks.core.values import InvalidInputError
from checks.core.workflows import request
from checks.core.workflows import run as execute
from tests.helpers import assert_findings_name_the_fix, entry, inputs, ran
lazy from checks.core.values import Inputs, Outcome


def run(arguments: Sequence[str], given: Inputs) -> Outcome:
    return ran(request, execute, arguments, given)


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


def test_actionlint_fields_are_validated_before_reporting() -> None:
    malformed = FINDING.replace('"line": 7', '"line": "7"')
    with pytest.raises(InvalidInputError, match="ActionlintError in line"):
        _ = run((), inputs({}, malformed))


def test_clean_actionlint_output_reports_the_stale_workflow_exception() -> None:
    excepting = entry(".github/workflows/ci.yml", "workflows/expression")
    found = run((), inputs({"exceptions.toml": excepting}))
    assert found.status == 1
    assert "matches no finding" in next(iter(found.lines))
