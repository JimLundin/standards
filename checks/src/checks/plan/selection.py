from dataclasses import dataclass, field, replace
from typing import Literal
lazy from collections.abc import Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.base.values import Verdict, required
from checks.plan.declaration import Context, Unit
from checks.plan.results import Kind, Status, Tier, UnitResult, at_least
from checks.plan.suites import Suite, Suites, active
from checks.plan.units import PROJECT, SOURCE_CANDIDATE

type Mode = Literal["run", "verify", "verify-plan", "affected", "plan"]
type Action = Literal["run", "recorded", "unproven", "declared"]

SUITE = "suite"
SETTLED: FrozenList[Status] = FrozenList(("recorded", "unproven"))
VERIFYING: FrozenOrderedSet[Mode] = FrozenOrderedSet(("verify", "verify-plan"))
FOLLOWING: FrozenOrderedDict[str, FrozenList[str]] = FrozenOrderedDict({
    PROJECT: FrozenList((SOURCE_CANDIDATE,))
})


@dataclass(frozen=True, slots=True)
class Selection:
    tier: Tier
    mode: Mode = "run"
    lookup: bool = True
    checks: FrozenList[str] | None = None
    suites: FrozenList[str] | None = None
    suite: str | None = None
    strict: bool = False


@dataclass(frozen=True, slots=True)
class Project:
    language: str
    members: FrozenList[str]
    suites: Suites
    context: Context


@dataclass(frozen=True, slots=True)
class Passes:
    keys: FrozenOrderedDict[tuple[str, str], str]
    recorded: FrozenOrderedSet[str]

    def key(self, check: str, scope: str) -> str | None:
        return self.keys.get((check, scope))

    def holds(self, check: str, scope: str) -> bool:
        return self.key(check, scope) in self.recorded


@dataclass(frozen=True, slots=True)
class Scoped:
    scope: str
    key: str | None
    action: Action


@dataclass(frozen=True, slots=True)
class Planned[T: (Unit, Suite)]:
    declared: T
    scopes: FrozenList[Scoped]
    results: FrozenList[UnitResult]
    selected: FrozenList[str] | None


@dataclass(frozen=True, slots=True)
class Plan:
    checks: FrozenList[Planned[Unit]] = field(default_factory=FrozenList)
    suites: FrozenList[Planned[Suite]] = field(default_factory=FrozenList)
    errors: FrozenList[str] = field(default_factory=FrozenList)


def reaches(tier: Tier, unit: Unit) -> bool:
    return at_least(tier, unit.tier) and at_least(unit.last, tier)


def chosen(selection: Selection, unit: Unit) -> bool:
    return reaches(selection.tier, unit) and (
        selection.checks is None or unit.check in selection.checks
    )


def chosen_units(
    selection: Selection, units: Sequence[Unit]
) -> FrozenList[Unit]:
    return FrozenList(unit for unit in units if chosen(selection, unit))


def tier_suites(selection: Selection, project: Project) -> FrozenList[Suite]:
    return FrozenList(
        suite
        for suite in project.suites.entries
        if active(suite, selection.tier)
        and (selection.suites is None or suite.name in selection.suites)
    )


def chosen_suites(selection: Selection, project: Project) -> FrozenList[Suite]:
    return FrozenList(
        suite
        for suite in tier_suites(selection, project)
        if not selection.suite or suite.name == selection.suite
    )


def unknown(
    option: str, names: Sequence[str], offered: Sequence[str], what: str
) -> FrozenList[str]:
    fix = (
        f"name one of {', '.join(offered)}"
        if offered
        else f"leave {option} out, since there is no {what}"
    )
    return FrozenList(
        f"{option} names {name}, which is no {what}; fix: {fix}"
        for name in names
        if name not in offered
    )


def selection_errors(
    selection: Selection, project: Project, units: Sequence[Unit]
) -> FrozenList[str]:
    suite = f"suite that {selection.tier} runs"
    return FrozenList((
        *unknown(
            "--checks",
            selection.checks or (),
            FrozenList(unit.check for unit in units),
            f"check of {project.language}",
        ),
        *project.suites.problems,
        *unknown(
            "--suites",
            selection.suites or (),
            FrozenList(
                suite.name
                for suite in tier_suites(
                    replace(selection, suites=None), project
                )
            ),
            suite,
        ),
        *unknown(
            "--suite",
            (selection.suite,) if selection.suite else (),
            FrozenList(suite.name for suite in tier_suites(selection, project)),
            suite,
        ),
    ))


def known(project: Project, passes: Passes, unit: Unit, scope: str) -> bool:
    return passes.holds(unit.check, scope) or (
        scope == PROJECT
        and unit.sources is not None
        and passes.holds(unit.check, SOURCE_CANDIDATE)
        and unit.sources.available(project.context)
    )


def action(selection: Selection, *, proven: bool) -> Action:
    if proven:
        return "recorded"
    return "unproven" if selection.mode in VERIFYING else "run"


def selected(
    selection: Selection, scopes: Sequence[Scoped]
) -> FrozenList[str] | None:
    unrecorded = FrozenList(
        scoped.scope for scoped in scopes if scoped.action == "run"
    )
    runs = selection.mode == "run" and (bool(unrecorded) or not scopes)
    return unrecorded if runs else None


def declared_status(verdict: Verdict, *, strict: bool) -> Status:
    if strict and verdict.status == "skipped" and verdict.fix is not None:
        return "failed"
    return verdict.status


def credited(verdict: Verdict, scope: str) -> Verdict:
    own = verdict.owned.get(scope)
    if verdict.status == "failed" and scope in verdict.passed:
        return Verdict("passed", findings=own or FrozenList())
    return replace(verdict, findings=own) if own is not None else verdict


def unchanged(
    check: str,
    scopes: Sequence[str],
    before: Mapping[tuple[str, str], str],
    after: Mapping[tuple[str, str], str],
) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(
        (scope, key)
        for scope in scopes
        if (key := after.get((check, scope))) is not None
        and key == before.get((check, scope))
    )


def recordable(
    check: str,
    scopes: Sequence[str],
    before: Mapping[tuple[str, str], str],
    after: Mapping[tuple[str, str], str],
) -> FrozenList[tuple[str, str]]:
    kept = unchanged(check, (*scopes, SOURCE_CANDIDATE), before, after)
    return FrozenList(
        (place, required(kept, place))
        for scope in scopes
        if scope in kept
        for place in (scope, *FOLLOWING.get(scope, FrozenList()))
        if place in kept
    )


def settled_status(action: Action) -> Status | None:
    return next((status for status in SETTLED if status == action), None)


def settled(
    project: Project, kind: Kind, name: str, scopes: Sequence[Scoped]
) -> FrozenList[UnitResult]:
    return FrozenList(
        UnitResult(
            language=project.language,
            kind=kind,
            unit=name,
            scope=scoped.scope,
            key=scoped.key,
            status=status,
            reason=None,
            fix=None,
            log=None,
            seconds=None,
            findings=(),
        )
        for scoped in scopes
        if (status := settled_status(scoped.action)) is not None
    )


def declared_check(
    selection: Selection, project: Project, unit: Unit, verdict: Verdict
) -> Planned[Unit]:
    result = UnitResult(
        language=project.language,
        kind="check",
        unit=unit.check,
        scope=PROJECT,
        key=None,
        status=declared_status(verdict, strict=selection.strict),
        reason=verdict.reason,
        fix=verdict.fix,
        log=None,
        seconds=None,
        findings=tuple(verdict.findings),
    )
    return Planned(
        unit,
        FrozenList((Scoped(PROJECT, None, "declared"),)),
        FrozenList((result,)),
        selected=None,
    )


def planned_check(
    selection: Selection, project: Project, passes: Passes, unit: Unit
) -> Planned[Unit]:
    if isinstance(unit.run, Verdict):
        return declared_check(selection, project, unit, unit.run)
    names = (
        (PROJECT,)
        if unit.scope == "project"
        else unit.packages or project.members
    )
    scopes = FrozenList(
        Scoped(
            scope,
            passes.key(unit.check, scope),
            action(selection, proven=known(project, passes, unit, scope)),
        )
        for scope in names
    )
    return Planned(
        unit,
        scopes,
        settled(project, "check", unit.check, scopes),
        selected(selection, scopes),
    )


def planned_suite(
    selection: Selection, project: Project, passes: Passes, suite: Suite
) -> Planned[Suite]:
    scoped = Scoped(
        suite.name,
        passes.key(SUITE, suite.name),
        action(selection, proven=passes.holds(SUITE, suite.name)),
    )
    scopes = FrozenList((scoped,))
    return Planned(
        suite,
        scopes,
        settled(project, "suite", suite.name, scopes),
        selected(selection, scopes),
    )


def unkeyed(
    planned: Sequence[Planned[Unit] | Planned[Suite]],
) -> FrozenList[str]:
    return FrozenList(
        (
            f"could not determine the key of {result.scope} for"
            f" {result.unit}; fix: plan in a Git worktree, where each"
            " unit has a key"
        )
        for unit in planned
        for result in unit.results
        if result.status == "unproven" and result.key is None
    )


def undecided(
    planned: Sequence[Planned[Unit] | Planned[Suite]],
) -> FrozenList[str]:
    return FrozenList(
        (
            f"{result.unit} failed without running, so no recorded pass can"
            f" prove it: {result.reason or 'no reason given'}; fix:"
            f" {result.fix or 'repair what the unit names, then verify again'}"
        )
        for unit in planned
        for result in unit.results
        if result.status == "failed"
    )


def unplanned(
    planned: Sequence[Planned[Unit] | Planned[Suite]],
) -> FrozenList[str]:
    return unkeyed(planned) + undecided(planned)


def plan(
    selection: Selection,
    project: Project,
    units: Sequence[Unit],
    passes: Passes,
) -> Plan:
    errors = selection_errors(selection, project, units)
    if errors:
        return Plan(errors=errors)
    consulted = (
        passes
        if selection.lookup
        else replace(passes, recorded=FrozenOrderedSet())
    )
    checks = FrozenList(
        planned_check(selection, project, consulted, unit)
        for unit in units
        if chosen(selection, unit)
    )
    suites = FrozenList(
        planned_suite(selection, project, consulted, suite)
        for suite in chosen_suites(selection, project)
    )
    if selection.mode == "verify-plan" and (
        errors := unplanned((*checks, *suites))
    ):
        return Plan(errors=errors)
    return Plan(checks, suites)


def affected(project: Project, planned: Plan) -> FrozenList[str]:
    packages = FrozenOrderedSet(
        scoped.scope
        for check in planned.checks
        for scoped in check.scopes
        if scoped.action == "run"
    )
    return FrozenList((
        *(member for member in project.members if member in packages),
        *(
            scoped.scope
            for suite in planned.suites
            for scoped in suite.scopes
            if scoped.action == "run"
        ),
    ))


def handed(unit: Unit, selected: FrozenList[str]) -> FrozenList[str]:
    return FrozenList() if unit.scope == "project" else selected


def run_scopes(scopes: Sequence[Scoped]) -> FrozenList[Scoped]:
    return FrozenList(
        scoped for scoped in scopes if scoped.action == "run"
    ) or FrozenList((Scoped(PROJECT, None, "run"),))
