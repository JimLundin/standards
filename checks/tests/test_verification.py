from dataclasses import replace

import pytest
from ordered.types import FrozenList

from checks.base.schema import InvalidInputError
from checks.plan.results import Kind, Status, UnitResult
from checks.plan.verification import (
    MissingPass,
    VerificationPlan,
    checked,
    exit_code,
    exit_status,
    projected,
    verify,
)

K1, K2, K3, K4 = ("1" * 40, "2" * 40, "3" * 40, "4" * 40)


def result(
    name: str, scope: str, key: str | None, status: Status, kind: Kind = "check"
) -> UnitResult:
    return UnitResult(
        language="rust",
        kind=kind,
        unit=name,
        scope=scope,
        key=key,
        status=status,
        reason=None,
        fix=None,
        log=None,
        seconds=None,
        findings=(),
    )


RESULTS = FrozenList((
    result("test", "proto", K1, "unproven"),
    result("test", "client", K2, "recorded"),
    result("test", "app", K3, "unproven"),
    result("lint", ".", K4, "unproven"),
    replace(result("types", ".", None, "skipped"), reason="no uv.lock"),
    result("scrub", "scrub", K2, "unproven", "suite"),
    result("lint", "lint", K1, "unproven", "suite"),
    result("browser", "browser", K3, "recorded", "suite"),
))


def test_the_plan_names_each_unproven_scope_and_the_units_to_run() -> None:
    found = projected(RESULTS, ())
    assert found == VerificationPlan(
        status="missing",
        missing=(
            MissingPass("proto", "test", K1),
            MissingPass("app", "test", K3),
            MissingPass(".", "lint", K4),
            MissingPass("scrub", "scrub", K2),
            MissingPass("lint", "lint", K1),
        ),
        checks=("lint", "test"),
        suites=("lint", "scrub"),
    )
    assert verify("missing", found) == found
    assert exit_code(found.status) == 1


def test_a_scope_without_a_key_is_planned_under_a_dash() -> None:
    found = projected((result("lint", ".", None, "unproven"),), ())
    assert found.missing == (MissingPass(".", "lint", "-"),)
    assert verify("missing", found) == found


@pytest.mark.parametrize(
    "results",
    [
        FrozenList[UnitResult](),
        FrozenList(told for told in RESULTS if told.status != "unproven"),
        FrozenList((
            result("lint", ".", K1, "passed"),
            result("test", ".", K2, "flaky"),
        )),
    ],
)
def test_a_tier_without_an_unproven_scope_is_proven(
    results: FrozenList[UnitResult],
) -> None:
    found = projected(results, ())
    assert found == VerificationPlan("proven", (), (), ())
    assert verify("proven", found) == found
    assert exit_code(found.status) == 0


@pytest.mark.parametrize("results", [FrozenList[UnitResult](), RESULTS])
def test_an_error_empties_the_plan(results: FrozenList[UnitResult]) -> None:
    found = projected(results, ("could not read recorded passes",))
    assert found == VerificationPlan("error", (), (), ())
    assert verify("error", found) == found
    assert exit_code(found.status) == 2


INVALID = "^Verification plan has an invalid missing pass or unit selection$"


@pytest.mark.parametrize(
    "plan",
    [
        VerificationPlan("missing", (MissingPass(".", "lint", "-"),), (), ()),
        VerificationPlan("missing", (), (), ()),
        VerificationPlan(
            "missing", (MissingPass(".", "Lint", "-"),), ("Lint",), ()
        ),
        VerificationPlan(
            "missing", (MissingPass("", "lint", "-"),), ("lint",), ()
        ),
        VerificationPlan(
            "missing", (MissingPass(".", "lint", "k"),), ("lint",), ()
        ),
    ],
)
def test_a_plan_whose_missing_passes_and_selection_disagree_is_refused(
    plan: VerificationPlan,
) -> None:
    with pytest.raises(InvalidInputError, match=INVALID):
        _ = verify("missing", plan)


def test_an_exit_status_names_the_plan_status() -> None:
    assert FrozenList(map(exit_status, ("0", "1", "2"))) == (
        "proven",
        "missing",
        "error",
    )
    with pytest.raises(InvalidInputError) as invalid:
        _ = exit_status("3")
    assert str(invalid.value) == "Invalid verification exit status 3"


def test_a_checked_plan_agrees_with_the_exit_status() -> None:
    plan = VerificationPlan(
        "missing", (MissingPass(".", "lint", "-"),), ("lint",), ()
    )
    assert checked("1", plan) == plan
    disagrees = "^Verification plan disagrees with the process exit status$"
    with pytest.raises(InvalidInputError, match=disagrees):
        _ = checked("0", plan)
