from dataclasses import replace
lazy from collections.abc import Mapping, Sequence

import pytest
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet
from standards_testkit.fixes import assert_lines_name_the_fix
from standards_testkit.helpers import load_suites as load
from standards_testkit.keyed import NO_SUITES, TRUE

from checks.base.git_index import Entry, Snapshot
from checks.base.values import Finding, Verdict
from checks.plan.declaration import Command, Context, Probe, Sources, Unit
from checks.plan.keys import Facts
from checks.plan.keys import keys as derive
from checks.plan.results import Kind, Status, Tier, UnitResult
from checks.plan.selection import (
    Passes,
    Plan,
    Project,
    Scoped,
    Selection,
    affected,
    chosen_units,
    credited,
    plan,
    recordable,
    run_scopes,
    unchanged,
)
from checks.plan.suites import Suite, Suites, Trigger

MEMBERS = FrozenList(("proto", "client", "app"))
COMMIT = Selection("commit")
VERIFY = Selection("commit", "verify")
VERIFY_PLAN = Selection("commit", "verify-plan")
AFFECTED = Selection("commit", "affected")
CONTEXT = Context("/project", "/standards", FrozenOrderedDict(), None, "/logs")
HERE = Context("/here", "/standards", FrozenOrderedDict(), None, "/logs")


def here(context: Context) -> bool:
    return context == HERE


def unasked(context: Context) -> bool:
    raise AssertionError(context)


def unkeyed(context: Context) -> str | None:
    raise AssertionError(context)


def unit(check: str, tier: Tier = "commit", last: Tier = "release") -> Unit:
    return Unit(check, tier, "project", TRUE, last)


def batch(check: str, *packages: str) -> Unit:
    return Unit(
        check, "commit", "packages", TRUE, packages=FrozenList(packages)
    )


def suite(name: str, *tiers: str) -> Suite:
    return Suite(
        name,
        FrozenList((f"tools/{name}.sh",)),
        FrozenList(Trigger(tier) for tier in tiers or ("commit",)),
    )


def project(*suites: Suite, problems: Sequence[str] = ()) -> Project:
    return Project(
        "rust",
        MEMBERS,
        Suites(FrozenList(suites), FrozenList(problems)),
        CONTEXT,
    )


def passes(
    keys: Mapping[tuple[str, str], str], recorded: Sequence[str] = ()
) -> Passes:
    return Passes(FrozenOrderedDict(keys), FrozenOrderedSet(recorded))


def planned(
    arguments: Selection,
    units: Sequence[Unit],
    proof: Passes,
    within: Project | None = None,
) -> Plan:
    found = plan(arguments, within or project(), units, proof)
    assert_lines_name_the_fix(found.errors)
    return found


def actions(found: Plan) -> FrozenList[tuple[str, str, str | None, str]]:
    return FrozenList(
        (name, scoped.scope, scoped.key, scoped.action)
        for name, scopes in (
            *((check.declared.check, check.scopes) for check in found.checks),
            *((suite.declared.name, suite.scopes) for suite in found.suites),
        )
        for scoped in scopes
    )


def running(found: Plan) -> FrozenList[tuple[str, FrozenList[str]]]:
    return FrozenList(
        (name, selected)
        for name, selected in (
            *((check.declared.check, check.selected) for check in found.checks),
            *((suite.declared.name, suite.selected) for suite in found.suites),
        )
        if selected is not None
    )


def results(found: Plan) -> FrozenList[UnitResult]:
    return FrozenList(
        result
        for unit in (*found.checks, *found.suites)
        for result in unit.results
    )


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


def sourced(
    check: str, available: Probe, run: Command | Verdict = TRUE
) -> Unit:
    return Unit(
        check,
        "commit",
        "project",
        run,
        sources=Sources("host", available, unasked, unkeyed),
    )


@pytest.mark.parametrize(
    ("tier", "expected"),
    [
        ("commit", ("lint",)),
        ("step", ("lint", "test")),
        ("release", ("lint", "test-release", "mutation")),
    ],
)
def test_a_tier_runs_the_units_from_their_first_tier_to_their_last(
    tier: Tier, expected: Sequence[str]
) -> None:
    units = (
        unit("lint"),
        unit("test", "step", "step"),
        unit("test-release", "release"),
        unit("mutation", "release"),
    )
    found = planned(Selection(tier), units, passes({}))
    assert tuple(check.declared.check for check in found.checks) == expected


def test_a_unit_whose_last_tier_is_commit_runs_at_commit_only() -> None:
    units = (unit("quick", "commit", "commit"),)
    assert running(planned(COMMIT, units, passes({}))) == (("quick", (".",)),)
    assert planned(Selection("step"), units, passes({})).checks == ()


def test_checks_selects_the_named_units_in_the_declared_order() -> None:
    units = (unit("format"), unit("lint"), unit("types"))
    arguments = replace(COMMIT, checks=FrozenList(("types", "format")))
    found = planned(arguments, units, passes({}))
    assert running(found) == (("format", (".",)), ("types", (".",)))


def test_an_empty_checks_selection_plans_no_check_and_is_no_error() -> None:
    arguments = replace(COMMIT, checks=FrozenList())
    found = planned(arguments, (unit("lint"),), passes({}), project(suite("e")))
    assert found.errors == ()
    assert found.checks == ()
    assert running(found) == (("e", ("e",)),)


def test_checks_accepts_a_unit_of_another_tier_and_plans_nothing_for_it() -> (
    None
):
    units = (unit("lint"), unit("mutation", "release"))
    arguments = replace(COMMIT, checks=FrozenList(("mutation",)))
    found = planned(arguments, units, passes({}))
    assert found == Plan()


def test_an_unknown_check_is_an_error_naming_the_checks_before_any_unit() -> (
    None
):
    units = (unit("format"), unit("mutation", "release"))
    arguments = replace(COMMIT, checks=FrozenList(("format", "nope", "typo")))
    found = planned(arguments, units, passes({}), project(suite("example")))
    assert found == Plan(
        errors=FrozenList((
            (
                "--checks names nope, which is no check of rust; fix: name one"
                " of format, mutation"
            ),
            (
                "--checks names typo, which is no check of rust; fix: name one"
                " of format, mutation"
            ),
        ))
    )


def test_an_unknown_check_of_a_gate_without_units_names_no_alternative() -> (
    None
):
    arguments = replace(VERIFY, checks=FrozenList(("nope",)))
    assert planned(arguments, (), passes({})).errors == (
        (
            "--checks names nope, which is no check of rust; fix: leave --checks"
            " out, since there is no check of rust"
        ),
    )


def test_suites_selects_the_named_suites_of_the_tier() -> None:
    within = project(suite("a"), suite("b"), suite("slow", "release"))
    arguments = replace(COMMIT, suites=FrozenList(("b",)))
    assert running(planned(arguments, (), passes({}), within)) == (
        ("b", ("b",)),
    )
    assert running(planned(COMMIT, (), passes({}), within)) == (
        ("a", ("a",)),
        ("b", ("b",)),
    )


def test_a_suite_runs_from_the_tier_of_its_earliest_trigger() -> None:
    within = project(suite("browser", "release", "step"))
    assert planned(COMMIT, (), passes({}), within).suites == ()
    for tier in ("step", "release"):
        found = planned(Selection(tier), (), passes({}), within)
        assert running(found) == (("browser", ("browser",)),)


def test_an_empty_suites_selection_plans_no_suite_and_is_no_error() -> None:
    arguments = replace(COMMIT, suites=FrozenList())
    found = planned(arguments, (unit("lint"),), passes({}), project(suite("a")))
    assert found.errors == ()
    assert found.suites == ()
    assert running(found) == (("lint", (".",)),)


@pytest.mark.parametrize("names", [("typo",), ("example", "typo")])
def test_an_unknown_suite_is_an_error_naming_the_suites_before_any_unit(
    names: Sequence[str],
) -> None:
    within = project(suite("example"), suite("other"), suite("slow", "release"))
    arguments = replace(VERIFY, suites=FrozenList(names))
    recorded = passes({("suite", "example"): "k1"}, ("k1",))
    assert planned(arguments, (unit("lint"),), recorded, within) == Plan(
        errors=FrozenList((
            (
                "--suites names typo, which is no suite that commit runs; fix:"
                " name one of example, other"
            ),
        ))
    )


def test_suites_rejects_a_suite_the_tier_does_not_run() -> None:
    within = project(suite("slow", "release"))
    arguments = replace(COMMIT, suites=FrozenList(("slow",)))
    assert planned(arguments, (), passes({}), within).errors == (
        (
            "--suites names slow, which is no suite that commit runs; fix: leave"
            " --suites out, since there is no suite that commit runs"
        ),
    )
    release = replace(arguments, tier="release")
    assert running(planned(release, (), passes({}), within)) == (
        ("slow", ("slow",)),
    )


def test_suite_selects_one_suite_of_the_tier() -> None:
    within = project(suite("a"), suite("b"))
    arguments = replace(COMMIT, suite="b")
    assert running(planned(arguments, (), passes({}), within)) == (
        ("b", ("b",)),
    )


def test_an_empty_suite_name_selects_every_suite() -> None:
    within = project(suite("a"), suite("b"))
    found = planned(replace(COMMIT, suite=""), (), passes({}), within)
    assert running(found) == (("a", ("a",)), ("b", ("b",)))


def test_suite_rejects_a_suite_the_tier_does_not_run() -> None:
    within = project(suite("a"), suite("slow", "release"))
    arguments = replace(COMMIT, suite="slow")
    assert planned(arguments, (unit("lint"),), passes({}), within) == Plan(
        errors=FrozenList((
            (
                "--suite names slow, which is no suite that commit runs; fix:"
                " name one of a"
            ),
        ))
    )


def test_suite_rejects_a_suite_that_suites_leaves_out() -> None:
    within = project(suite("a"), suite("b"))
    arguments = replace(COMMIT, suite="b", suites=FrozenList(("a",)))
    assert planned(arguments, (), passes({}), within).errors == (
        (
            "--suite names b, which is no suite that commit runs; fix: name one"
            " of a"
        ),
    )
    both = replace(arguments, suites=FrozenList(("a", "b")))
    assert running(planned(both, (), passes({}), within)) == (("b", ("b",)),)


def test_a_problem_of_checks_toml_is_an_error_before_any_unit() -> None:
    problem = "checks.toml: suite 1 has no command; fix: set `command`"
    within = project(suite("a"), problems=(problem,))
    assert planned(COMMIT, (unit("lint"),), passes({}), within) == Plan(
        errors=FrozenList((problem,))
    )


def test_a_recorded_key_proves_a_project_unit_and_nothing_runs() -> None:
    found = planned(
        COMMIT,
        (unit("lint"), unit("types")),
        passes({("lint", "."): "k1", ("types", "."): "k2"}, ("k1",)),
    )
    assert actions(found) == (
        ("lint", ".", "k1", "recorded"),
        ("types", ".", "k2", "run"),
    )
    assert running(found) == (("types", (".",)),)


def test_no_cache_runs_a_unit_whose_key_is_recorded() -> None:
    arguments = replace(COMMIT, lookup=False)
    proof = passes(
        {("api", "."): "k1", ("api", "@sources"): "k2", ("suite", "a"): "k3"},
        ("k1", "k2", "k3"),
    )
    found = planned(
        arguments, (sourced("api", unasked),), proof, project(suite("a"))
    )
    assert actions(found) == (
        ("api", ".", "k1", "run"),
        ("a", "a", "k3", "run"),
    )
    assert results(found) == ()


def test_a_unit_without_a_key_runs_and_has_no_key() -> None:
    found = planned(COMMIT, (unit("lint"), batch("test")), passes({}, ("k1",)))
    assert actions(found) == (
        ("lint", ".", None, "run"),
        ("test", "proto", None, "run"),
        ("test", "client", None, "run"),
        ("test", "app", None, "run"),
    )


def test_a_recorded_sources_key_proves_the_project_where_it_is_available() -> (
    None
):
    keys = {("api", "."): "k1", ("api", "@sources"): "k2"}
    proof = passes(keys, ("k2",))
    units = (sourced("api", here),)
    proven = planned(COMMIT, units, proof, replace(project(), context=HERE))
    assert actions(proven) == (("api", ".", "k1", "recorded"),)
    assert running(proven) == ()
    elsewhere = planned(COMMIT, units, proof)
    assert actions(elsewhere) == (("api", ".", "k1", "run"),)
    verified = planned(VERIFY, units, proof)
    assert actions(verified) == (("api", ".", "k1", "unproven"),)


def test_the_sources_are_not_asked_about_unless_only_their_key_is_recorded() -> (
    None
):
    keys = {("api", "."): "k1", ("api", "@sources"): "k2"}
    units = (sourced("api", unasked),)
    recorded = planned(COMMIT, units, passes(keys, ("k1", "k2")))
    assert actions(recorded) == (("api", ".", "k1", "recorded"),)
    unrecorded = planned(COMMIT, units, passes(keys, ("k3",)))
    assert actions(unrecorded) == (("api", ".", "k1", "run"),)
    unkeyed = planned(COMMIT, units, passes({("api", "."): "k1"}, ("k2",)))
    assert actions(unkeyed) == (("api", ".", "k1", "run"),)
    other = replace(COMMIT, checks=FrozenList(("lint",)))
    unchosen = planned(other, (*units, unit("lint")), passes(keys, ("k2",)))
    assert running(unchosen) == (("lint", (".",)),)
    later = replace(sourced("api", unasked), tier="release")
    assert planned(COMMIT, (later,), passes(keys, ("k2",))) == Plan()


def test_a_unit_that_declares_no_sources_is_not_proven_by_a_sources_key() -> (
    None
):
    keys = {("lint", "."): "k1", ("lint", "@sources"): "k2"}
    found = planned(COMMIT, (unit("lint"),), passes(keys, ("k2",)))
    assert actions(found) == (("lint", ".", "k1", "run"),)


def test_a_sources_key_proves_no_package_and_no_suite() -> None:
    keys = {
        ("lint", "proto"): "k1",
        ("lint", "@sources"): "k2",
        ("suite", "a"): "k3",
        ("suite", "@sources"): "k2",
    }
    packaged = replace(sourced("lint", unasked), scope="packages")
    found = planned(
        COMMIT,
        (replace(packaged, packages=FrozenList(("proto",))),),
        passes(keys, ("k2",)),
        project(suite("a")),
    )
    assert actions(found) == (
        ("lint", "proto", "k1", "run"),
        ("a", "a", "k3", "run"),
    )


def test_verifying_reports_each_scope_without_a_recorded_pass_as_unproven() -> (
    None
):
    keys = {
        ("lint", "."): "k1",
        ("types", "."): "k2",
        ("suite", "a"): "k3",
        ("suite", "b"): "k4",
    }
    given = (
        (unit("lint"), unit("types")),
        passes(keys, ("k2", "k4")),
        project(suite("a"), suite("b")),
    )
    found = planned(VERIFY, *given)
    assert actions(found) == (
        ("lint", ".", "k1", "unproven"),
        ("types", ".", "k2", "recorded"),
        ("a", "a", "k3", "unproven"),
        ("b", "b", "k4", "recorded"),
    )
    assert running(found) == ()
    assert results(found) == (
        result("lint", ".", "k1", "unproven"),
        result("types", ".", "k2", "recorded"),
        result("a", "a", "k3", "unproven", "suite"),
        result("b", "b", "k4", "recorded", "suite"),
    )
    assert planned(replace(VERIFY, mode="verify-plan"), *given) == found


def test_verifying_reports_a_scope_without_a_key_as_unproven() -> None:
    found = planned(
        VERIFY,
        (unit("lint"), batch("test", "proto")),
        passes({("lint", "."): "k1"}, ("k1",)),
        project(suite("a")),
    )
    assert results(found) == (
        result("lint", ".", "k1", "recorded"),
        result("test", "proto", None, "unproven"),
        result("a", "a", None, "unproven", "suite"),
    )


def test_a_verification_plan_of_a_scope_without_a_key_is_an_error() -> None:
    found = planned(
        VERIFY_PLAN,
        (unit("lint"), batch("test", "proto")),
        passes({("lint", "."): "k1"}, ("k1",)),
        project(suite("a")),
    )
    assert found == Plan(
        errors=FrozenList((
            (
                "could not determine the key of proto for test; fix: plan in a"
                " Git worktree, where each unit has a key"
            ),
            (
                "could not determine the key of a for a; fix: plan in a Git"
                " worktree, where each unit has a key"
            ),
        ))
    )


def test_a_package_check_selects_the_packages_without_a_recorded_pass() -> None:
    keys = {
        ("lint", "proto"): "k1",
        ("lint", "client"): "k2",
        ("lint", "app"): "k3",
    }
    found = planned(COMMIT, (batch("lint"),), passes(keys, ("k2",)))
    assert actions(found) == (
        ("lint", "proto", "k1", "run"),
        ("lint", "client", "k2", "recorded"),
        ("lint", "app", "k3", "run"),
    )
    assert running(found) == (("lint", ("proto", "app")),)
    assert results(found) == (result("lint", "client", "k2", "recorded"),)


def test_a_package_check_covers_only_the_packages_it_names() -> None:
    found = planned(COMMIT, (batch("core", "client", "proto"),), passes({}))
    assert running(found) == (("core", ("client", "proto")),)


def test_a_package_check_with_every_pass_recorded_does_not_run() -> None:
    keys = {("lint", "proto"): "k1", ("lint", "client"): "k2"}
    found = planned(
        COMMIT, (batch("lint", "proto", "client"),), passes(keys, ("k1", "k2"))
    )
    assert actions(found) == (
        ("lint", "proto", "k1", "recorded"),
        ("lint", "client", "k2", "recorded"),
    )
    assert running(found) == ()


def test_a_package_check_of_no_package_runs_once_and_verifies_as_nothing() -> (
    None
):
    empty = Project("rust", FrozenList(), NO_SUITES, CONTEXT)
    units = (batch("lint"),)
    assert running(planned(COMMIT, units, passes({}), empty)) == (("lint", ()),)
    verified = planned(VERIFY, units, passes({}), empty)
    assert verified.errors == ()
    assert actions(verified) == ()
    assert running(verified) == ()


def test_verifying_a_package_check_reports_only_its_unrecorded_packages() -> (
    None
):
    keys = {("lint", "proto"): "k1", ("lint", "client"): "k2"}
    found = planned(
        VERIFY, (batch("lint", "proto", "client"),), passes(keys, ("k1",))
    )
    assert actions(found) == (
        ("lint", "proto", "k1", "recorded"),
        ("lint", "client", "k2", "unproven"),
    )
    assert running(found) == ()


def test_affected_marks_what_a_run_would_check_and_runs_nothing() -> None:
    keys = {
        ("format", "."): "k0",
        ("lint", "proto"): "k1",
        ("lint", "client"): "k2",
        ("lint", "app"): "k3",
        ("suite", "a"): "k6",
    }
    units = (unit("format"), batch("lint"), batch("empty"))
    within = Project(
        "rust",
        MEMBERS,
        Suites(FrozenList((suite("a"), suite("b"))), FrozenList()),
        CONTEXT,
    )
    found = planned(AFFECTED, units, passes(keys, ("k1", "k3", "k6")), within)
    assert actions(found) == (
        ("format", ".", "k0", "run"),
        ("lint", "proto", "k1", "recorded"),
        ("lint", "client", "k2", "run"),
        ("lint", "app", "k3", "recorded"),
        ("empty", "proto", None, "run"),
        ("empty", "client", None, "run"),
        ("empty", "app", None, "run"),
        ("a", "a", "k6", "recorded"),
        ("b", "b", None, "run"),
    )
    assert running(found) == ()
    assert affected(within, found) == ("proto", "client", "app", "b")
    assert results(found) == (
        result("lint", "proto", "k1", "recorded"),
        result("lint", "app", "k3", "recorded"),
        result("a", "a", "k6", "recorded", "suite"),
    )


def test_affected_lists_packages_in_workspace_order_and_then_suites() -> None:
    keys = {
        ("format", "."): "k0",
        ("lint", "proto"): "k1",
        ("lint", "client"): "k2",
        ("lint", "app"): "k3",
        ("core", "app"): "k4",
        ("core", "proto"): "k5",
        ("suite", "a"): "k6",
        ("suite", "b"): "k7",
    }
    units = (unit("format"), batch("core", "app", "proto"), batch("lint"))
    within = project(suite("a"), suite("b"))
    proven = passes(keys, ("k1", "k2", "k3", "k5", "k6"))
    found = planned(AFFECTED, units, proven, within)
    assert affected(within, found) == ("app", "b")
    stale = planned(AFFECTED, units, passes(keys, ("k2", "k4", "k7")), within)
    assert affected(within, stale) == ("proto", "app", "a")
    everything = passes(keys, ("k1", "k2", "k3", "k4", "k5", "k6", "k7"))
    assert affected(within, planned(AFFECTED, units, everything, within)) == ()
    only_checks = replace(AFFECTED, checks=FrozenList(("format",)))
    unlisted = planned(only_checks, units, passes(keys), within)
    assert affected(within, unlisted) == ("a", "b")


def test_affected_of_a_package_check_of_no_package_runs_nothing() -> None:
    empty = Project("rust", FrozenList(), NO_SUITES, CONTEXT)
    found = planned(AFFECTED, (batch("lint"),), passes({}), empty)
    assert actions(found) == ()
    assert running(found) == ()
    assert affected(empty, found) == ()


def test_a_unit_declared_failed_cannot_be_planned_from_recorded_passes() -> (
    None
):
    units = (
        unit("lint"),
        Unit("core", "commit", "project", Verdict("failed", "no metadata")),
        Unit("fork", "commit", "project", Verdict("skipped", "none", "use it")),
        Unit("bare", "commit", "project", Verdict("failed")),
    )
    proof = passes({("lint", "."): "k1"})
    unprovable = "failed without running, so no recorded pass can prove it:"
    repair = "fix: repair what the unit names, then verify again"
    core = f"core {unprovable} no metadata; {repair}"
    fork = f"fork {unprovable} none; fix: use it"
    bare = f"bare {unprovable} no reason given; {repair}"
    assert planned(VERIFY_PLAN, units[:1], proof).errors == ()
    assert planned(VERIFY_PLAN, units, proof).errors == (core, bare)
    found = planned(replace(VERIFY_PLAN, strict=True), units, proof)
    assert found == Plan(errors=FrozenList((core, fork, bare)))
    verified = planned(replace(VERIFY, strict=True), units, proof)
    assert verified.errors == ()
    assert FrozenList(told.status for told in results(verified)) == (
        "unproven",
        "failed",
        "failed",
        "failed",
    )
    unkeyed = planned(replace(VERIFY_PLAN, strict=True), units, passes({}))
    first, *rest = unkeyed.errors
    assert first.startswith("could not determine the key of . for lint")
    assert FrozenList(rest) == found.errors


def test_a_declared_verdict_is_never_keyed_looked_up_or_run() -> None:
    verdict = Verdict("skipped", "no uv.lock")
    units = (replace(sourced("types", unasked, verdict), scope="packages"),)
    proof = passes(
        {("types", "."): "k1", ("types", "@sources"): "k2"}, ("k1", "k2")
    )
    for arguments in (
        COMMIT,
        VERIFY,
        VERIFY_PLAN,
        AFFECTED,
        replace(COMMIT, lookup=False),
    ):
        found = planned(arguments, units, proof)
        assert actions(found) == (("types", ".", None, "declared"),)
        assert running(found) == ()
        assert results(found) == (
            replace(result("types", ".", None, "skipped"), reason="no uv.lock"),
        )


def declared(verdict: Verdict, *, ci: bool) -> UnitResult:
    found = planned(
        replace(VERIFY, strict=ci),
        (Unit("types", "commit", "project", verdict),),
        passes({}),
    )
    (only,) = results(found)
    return only


def test_a_declared_verdict_reports_its_status_reason_and_findings() -> None:
    finding = Finding("doc-links", "broken link", "README.md", 3)
    verdict = Verdict(
        "failed", "cargo metadata failed", None, FrozenList((finding,))
    )
    assert declared(verdict, ci=True) == replace(
        result("types", ".", None, "failed"),
        reason="cargo metadata failed",
        findings=(finding,),
    )


@pytest.mark.parametrize(
    ("verdict", "ci", "status"),
    [
        (Verdict("skipped", "no uv.lock"), False, "skipped"),
        (Verdict("skipped", "no uv.lock"), True, "skipped"),
        (Verdict("skipped", "no fork", "use Linux"), False, "skipped"),
        (Verdict("skipped", "no fork", "use Linux"), True, "failed"),
        (Verdict("passed", "no libraries", "add one"), True, "passed"),
        (Verdict("flaky", "retried", "fix the test"), True, "flaky"),
    ],
)
def test_ci_fails_a_declared_skip_that_names_a_fix(
    verdict: Verdict, *, ci: bool, status: str
) -> None:
    found = declared(verdict, ci=ci)
    assert (found.status, found.reason, found.fix) == (
        status,
        verdict.reason,
        verdict.fix,
    )


CHECKS_TOML = """
[[suite]]
name = "scrub"
command = ["tools/scrub.py", "--check"]
[[suite.when]]
tier = "commit"

[[suite]]
name = "browser"
command = ["tools/e2e.sh"]
[[suite.when]]
tier = "release"
"""


def test_planning_reads_the_keys_and_suites_the_gate_derives() -> None:
    entry = Entry("src/app.py", "100644", "a" * 40)
    snapshot = Snapshot(
        "/project",
        "",
        "tree",
        FrozenList((entry,)),
        FrozenList((entry,)),
        FrozenList(),
    )
    facts = Facts(
        "python", "commit", "tree", "uv 0.13.8", "", FrozenOrderedDict(), None
    )
    declared = (unit("format"), unit("lint"))
    keys_found = derive(
        facts,
        replace(CONTEXT, snapshot=snapshot),
        declared,
        load(CHECKS_TOML, "python", FrozenList()),
    )
    assert not keys_found.errors
    keys = keys_found.keys
    within = Project(
        "python",
        FrozenList(),
        load(CHECKS_TOML, "python", FrozenList()),
        CONTEXT,
    )
    lint, scrub = (keys.get(("lint", ".")), keys.get(("suite", "scrub")))
    assert lint is not None
    assert scrub is not None
    found = planned(VERIFY, declared, passes(keys, (lint, scrub)), within)
    assert actions(found) == (
        ("format", ".", keys.get(("format", ".")), "unproven"),
        ("lint", ".", lint, "recorded"),
        ("scrub", "scrub", scrub, "recorded"),
    )
    assert len(FrozenOrderedSet(keys.values())) == len(keys)


def test_the_chosen_units_reach_the_tier_and_the_named_checks() -> None:
    lint, types, format_ = unit("lint"), unit("types", "step"), unit("format")
    units = (lint, types, format_)
    assert chosen_units(COMMIT, units) == (lint, format_)
    named = Selection("commit", checks=FrozenList(("format", "types")))
    assert chosen_units(named, units) == (format_,)
    assert chosen_units(COMMIT, ()) == ()


def test_a_failed_verdict_that_passed_the_scope_credits_it() -> None:
    failed = Verdict(
        "failed",
        "a is broken",
        "fix a",
        FrozenList((Finding("broken", "a is broken", "a.py", 1),)),
        FrozenList(("b",)),
    )
    assert credited(failed, "b") == Verdict("passed")
    assert credited(failed, "a") == failed
    assert credited(replace(failed, status="skipped"), "b").status == "skipped"
    passed = Verdict("passed", passed=FrozenList(("b",)))
    assert credited(passed, "b") is passed


def test_a_failed_scope_reports_only_the_findings_the_verdict_gives_it() -> (
    None
):
    own = Finding("mutation", "a survived", "a.py")
    failed = Verdict(
        "failed",
        findings=FrozenList((own, Finding("mutation", "c survived", "c.py"))),
        passed=FrozenList(("b",)),
        owned=FrozenOrderedDict({"a.py": FrozenList((own,))}),
    )
    assert credited(failed, "a.py") == replace(failed, findings=(own,))
    assert credited(failed, "b") == Verdict("passed")
    assert credited(failed, "c.py") is failed


def test_a_passed_scope_keeps_the_findings_the_verdict_gives_it() -> None:
    own = Finding("mutation", "b survived", "b.py")
    owned = FrozenOrderedDict({"b.py": FrozenList((own,))})
    failed = Verdict("failed", passed=FrozenList(("b.py",)), owned=owned)
    assert credited(failed, "b.py") == Verdict(
        "passed", findings=FrozenList((own,))
    )
    passed = Verdict("passed", findings=FrozenList((own,)), owned=owned)
    assert credited(passed, "b.py") == passed
    assert credited(passed, "c.py") is passed


type Placed = FrozenOrderedDict[tuple[str, str], str]

BEFORE: Placed = FrozenOrderedDict({
    ("lint", "a"): "1",
    ("lint", "b"): "2",
    ("lint", "."): "3",
    ("lint", "@sources"): "4",
    ("types", "c"): "5",
})
NONE: Placed = FrozenOrderedDict()


def changed(**given: str) -> Placed:
    return BEFORE | {("lint", scope): key for scope, key in given.items()}


def test_a_key_is_unchanged_when_the_run_left_it_as_it_was() -> None:
    after = changed(b="9", d="6")
    found = unchanged("lint", ("a", "b", "c", "d", "."), BEFORE, after)
    assert found == {"a": "1", ".": "3"}
    assert unchanged("types", ("c", "a"), BEFORE, after) == {"c": "5"}
    assert unchanged("lint", ("a",), BEFORE, NONE) == {}
    assert unchanged("lint", ("x",), NONE, NONE) == {}


def test_the_sources_key_is_recorded_right_after_the_project() -> None:
    found = recordable("lint", (".", "a"), BEFORE, BEFORE)
    assert found == ((".", "3"), ("@sources", "4"), ("a", "1"))
    assert recordable("lint", ("a", "b"), BEFORE, BEFORE) == (
        ("a", "1"),
        ("b", "2"),
    )


def test_a_changed_key_records_no_pass() -> None:
    project = changed(**{".": "9"})
    assert recordable("lint", (".", "a"), BEFORE, project) == (("a", "1"),)
    sources = changed(**{"@sources": "9"})
    assert recordable("lint", (".",), BEFORE, sources) == ((".", "3"),)
    assert recordable("types", (".",), BEFORE, BEFORE) == ()


def test_run_scopes_keep_only_the_scopes_to_run() -> None:
    ran = Scoped("client", "k1", "run")
    scopes = (Scoped("proto", "k0", "recorded"), ran)
    assert run_scopes(scopes) == FrozenList((ran,))


def test_run_scopes_fall_back_to_the_whole_project() -> None:
    scopes = (Scoped("proto", "k0", "recorded"),)
    assert run_scopes(scopes) == FrozenList((Scoped(".", None, "run"),))
