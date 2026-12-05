from dataclasses import replace
lazy from collections.abc import Mapping

import pytest
from checks.plan.arguments import (
    Arguments,
    Flags,
    arguments_of,
    in_ci,
    refusal,
    refused,
    rejection,
    selection_of,
)
from checks.plan.results import at_least
from checks.plan.selection import Selection
from ordered.types import FrozenList
from standards_testkit.helpers import assert_names_the_fix
lazy from checks.plan.results import Tier
lazy from checks.plan.selection import Mode

PLAIN = Flags(
    language="python",
    words=(),
    no_cache=False,
    verify=False,
    verify_plan=False,
    affected=False,
    plan=False,
    checks=None,
    suite=None,
    suites=None,
    duplication_base=None,
)
DEFAULT = Arguments(
    language="python",
    tier="commit",
    project=".",
    mode="run",
    lookup=True,
    checks=None,
    suite=None,
    suites=None,
    duplication_base=None,
)


def worded(*words: str) -> Flags:
    return replace(PLAIN, words=words)


def test_plain_flags_give_a_commit_run_of_the_current_folder() -> None:
    assert rejection(PLAIN) is None
    assert arguments_of(PLAIN) == DEFAULT


def test_a_tier_word_sets_the_tier_and_any_other_word_the_project() -> None:
    given = replace(worded("part", "release"), language="rust")
    assert rejection(given) is None
    assert arguments_of(given) == replace(
        DEFAULT, language="rust", tier="release", project="part"
    )


def test_each_flag_reaches_its_field() -> None:
    given = replace(
        PLAIN,
        no_cache=True,
        checks="lint,,test",
        suite="one",
        suites="a,b",
        duplication_base="main",
    )
    assert arguments_of(given) == replace(
        DEFAULT,
        lookup=False,
        checks=FrozenList(("lint", "test")),
        suite="one",
        suites=FrozenList(("a", "b")),
        duplication_base="main",
    )


def test_an_empty_selection_selects_nothing_and_none_selects_all() -> None:
    parsed = arguments_of(replace(PLAIN, checks="", suites=""))
    assert parsed.checks == FrozenList()
    assert parsed.suites == FrozenList()
    assert arguments_of(PLAIN).checks is None
    assert arguments_of(PLAIN).suites is None


def test_an_empty_suite_name_picks_no_single_suite() -> None:
    assert arguments_of(replace(PLAIN, suite="")).suite is None


@pytest.mark.parametrize(
    ("given", "mode"),
    [
        (PLAIN, "run"),
        (replace(PLAIN, verify=True), "verify"),
        (replace(PLAIN, verify_plan=True), "verify-plan"),
        (replace(PLAIN, verify=True, verify_plan=True), "verify-plan"),
        (replace(PLAIN, affected=True), "affected"),
        (replace(PLAIN, plan=True), "plan"),
    ],
)
def test_the_mode_is_the_dry_run_asked_for(given: Flags, mode: Mode) -> None:
    assert arguments_of(given).mode == mode


@pytest.mark.parametrize(
    ("given", "message"),
    [
        (
            replace(PLAIN, verify=True, no_cache=True),
            "--verify reads the recorded passes, which --no-cache ignores",
        ),
        (
            replace(PLAIN, verify_plan=True, no_cache=True),
            "--verify reads the recorded passes, which --no-cache ignores",
        ),
        (
            replace(PLAIN, verify=True, affected=True),
            "--verify and --affected are two dry runs; pick one",
        ),
        (
            replace(PLAIN, verify_plan=True, affected=True),
            "--verify and --affected are two dry runs; pick one",
        ),
        (
            replace(PLAIN, plan=True, affected=True),
            "--plan is a dry run of its own; drop --verify or --affected",
        ),
        (
            replace(PLAIN, plan=True, verify=True),
            "--plan is a dry run of its own; drop --verify or --affected",
        ),
        (
            replace(PLAIN, duplication_base=""),
            "--duplication-base needs a git revision",
        ),
        (worded("step", "a", "release"), "more than one tier: step release"),
        (worded("a", "step", "b"), "more than one project: a b"),
        (
            worded("release", "b", "commit", "a"),
            "more than one tier: release commit",
        ),
    ],
)
def test_flags_that_contradict_are_rejected(given: Flags, message: str) -> None:
    assert rejection(given) == message


@pytest.mark.parametrize(
    "given",
    [
        replace(PLAIN, no_cache=True),
        replace(PLAIN, affected=True, no_cache=True),
        replace(PLAIN, verify=True),
        replace(PLAIN, verify_plan=True),
        replace(PLAIN, duplication_base="HEAD"),
        replace(PLAIN, plan=True, no_cache=True),
        worded("step", "a"),
    ],
)
def test_flags_that_agree_are_accepted(given: Flags) -> None:
    assert rejection(given) is None


def test_tiers_are_ordered_commit_step_release() -> None:
    assert at_least("commit", "commit")
    assert at_least("step", "commit")
    assert at_least("release", "step")
    assert not at_least("commit", "step")
    assert not at_least("step", "release")


@pytest.mark.parametrize(
    ("environment", "expected"),
    [
        ({}, False),
        ({"CI": ""}, False),
        ({"CI": "false"}, False),
        ({"CI": "true"}, True),
        ({"CI": "1"}, True),
    ],
)
def test_ci_is_a_set_ci_variable_other_than_false(
    environment: Mapping[str, str], *, expected: bool
) -> None:
    assert in_ci(environment) is expected


@pytest.mark.parametrize("tier", ["step", "release"])
def test_step_and_release_refuse_to_run_outside_ci(tier: Tier) -> None:
    environment = {"CI": "false", "STANDARDS_LOCAL_TIERS": "0"}
    message = refusal(arguments_of(worded(tier)), environment) or ""
    assert message == (
        f"{tier} runs only in CI; fix: set STANDARDS_LOCAL_TIERS=1 on a"
        " machine the owner allows"
    )
    assert_names_the_fix(message)


@pytest.mark.parametrize(
    ("given", "environment"),
    [
        (worded("commit"), {}),
        (PLAIN, {}),
        (worded("step"), {"CI": "true"}),
        (worded("release"), {"STANDARDS_LOCAL_TIERS": "1"}),
        (replace(worded("step"), verify=True), {}),
        (replace(worded("release"), verify_plan=True), {}),
        (replace(worded("release"), affected=True), {}),
    ],
)
def test_commit_ci_the_local_switch_and_dry_runs_are_allowed(
    given: Flags, environment: Mapping[str, str]
) -> None:
    assert refusal(arguments_of(given), environment) is None


def test_a_run_is_refused_outside_ci_before_a_missing_project() -> None:
    step = arguments_of(worded("step", "gone"))
    outside = {"CI": "false"}
    refusing = refusal(step, outside)
    assert refused(step, outside, folder=False) == refusing
    assert refused(step, outside, folder=True) == refusing
    assert refused(step, {"CI": "true"}, folder=True) is None


@pytest.mark.parametrize("budget", ["0", "-5", "ten", "", "07"])
def test_a_budget_that_is_no_number_of_seconds_is_refused(budget: str) -> None:
    commit = arguments_of(worded())
    told = refused(commit, {"STANDARDS_UNIT_BUDGET": budget}, folder=True)
    assert told == (
        f"STANDARDS_UNIT_BUDGET is {budget}; fix: give the seconds a unit"
        " may run"
    )
    assert (
        refused(commit, {"STANDARDS_UNIT_BUDGET": "7200"}, folder=True) is None
    )


def test_a_missing_project_folder_is_refused() -> None:
    commit = arguments_of(worded("gone"))
    assert refused(commit, {}, folder=False) == "gone is no project folder"
    assert refused(commit, {}, folder=True) is None


def test_the_selection_is_the_arguments_and_whether_ci_runs_them() -> None:
    chosen = replace(
        DEFAULT,
        tier="step",
        mode="verify",
        lookup=False,
        checks=FrozenList(("lint",)),
        suite="one",
        suites=FrozenList(("one", "two")),
    )
    assert selection_of(chosen, {"CI": "true"}) == Selection(
        "step",
        "verify",
        lookup=False,
        checks=FrozenList(("lint",)),
        suites=FrozenList(("one", "two")),
        suite="one",
        strict=True,
    )
    assert selection_of(DEFAULT, {"CI": "false"}) == Selection("commit")


@pytest.mark.parametrize(
    ("tier", "environment", "expected"),
    [
        ("commit", {}, False),
        ("commit", {"CI": "true"}, True),
        ("step", {}, True),
        ("release", {"CI": "false"}, True),
    ],
)
def test_ci_step_and_release_fail_a_skip_that_names_a_fix(
    tier: Tier, environment: Mapping[str, str], *, expected: bool
) -> None:
    chosen = replace(DEFAULT, tier=tier)
    assert selection_of(chosen, environment).strict is expected
