from dataclasses import field, replace
from typing import Final, Literal, assert_never, final
lazy from collections.abc import Mapping, Sequence

from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
from standards_runtime.records import record

from checks.base.values import Failed, Passed, Reason, Skipped, Status, Verdict
from checks.plan.declaration import Context, Unit
from checks.plan.results import (
    CheckResult,
    Decision,
    Judged,
    LoggedRun,
    Recorded,
    SuiteResult,
    UnitResult,
    Unproven,
)
from checks.plan.suites import Suite, Suites
from checks.plan.units import PROJECT, SOURCE_CANDIDATE

type Mode = Literal["run", "verify"]
type Action = Literal["run", "recorded", "unproven", "declared"]
type Stage = Literal["fast", "slow", "all"]

SUITE: Final = "suite"
TESTING: Final = FrozenOrderedSet(("test", "doctest", "mutation"))
FOLLOWING: Final[FrozenOrderedDict[str, FrozenList[str]]] = FrozenOrderedDict({
    PROJECT: FrozenList((SOURCE_CANDIDATE,))
})


@final
@record
class Selection:
    mode: Mode = "run"
    checks: FrozenList[str] | None = None
    stage: Stage = "all"


@final
@record
class Project:
    language: str
    members: FrozenList[str]
    suites: Suites
    context: Context


@final
@record
class Passes:
    keys: FrozenOrderedDict[tuple[str, str], str]
    recorded: FrozenOrderedSet[str]

    def key(self, check: str, *, scope: str) -> str | None:
        return self.keys.get((check, scope))

    def holds(self, check: str, *, scope: str) -> bool:
        return self.key(check, scope=scope) in self.recorded


@final
@record
class Scoped:
    scope: str
    key: str | None
    action: Action


@final
@record
class Planned[T: (Unit, Suite)]:
    declared: T
    scopes: FrozenList[Scoped]
    results: FrozenList[UnitResult]
    selected: FrozenList[str] | None


@final
@record
class Plan:
    checks: FrozenList[Planned[Unit]] = field(default_factory=FrozenList)
    suites: FrozenList[Planned[Suite]] = field(default_factory=FrozenList)
    errors: FrozenList[str] = field(default_factory=FrozenList)


def stages_of(mode: Mode) -> FrozenList[Stage]:
    match mode:
        case "run":
            return FrozenList(("fast", "slow"))
        case "verify":
            return FrozenList(("all",))
        case _:
            assert_never(mode)


def chosen(selection: Selection, *, unit: Unit) -> bool:
    named = selection.checks is None or unit.check in selection.checks
    slow = unit.check in TESTING
    return named and selection.stage in {"all", "slow" if slow else "fast"}


def chosen_suites(
    selection: Selection, *, suites: Sequence[Suite]
) -> FrozenList[Suite]:
    return FrozenList(suites) if selection.stage != "fast" else FrozenList()


def chosen_units(
    selection: Selection, *, units: Sequence[Unit]
) -> FrozenList[Unit]:
    return FrozenList(unit for unit in units if chosen(selection, unit=unit))


def selection_errors(
    selection: Selection, *, project: Project, units: Sequence[Unit]
) -> FrozenList[str]:
    offered = FrozenList(unit.check for unit in units)
    return FrozenList((
        *project.suites.problems,
        *(
            (
                f"the part names the check {name}, which {project.language}"
                f" has none of; fix: name one of {', '.join(offered)}"
            )
            for name in selection.checks or ()
            if name not in offered
        ),
    ))


def known(project: Project, *, passes: Passes, unit: Unit, scope: str) -> bool:
    return passes.holds(unit.check, scope=scope) or (
        scope == PROJECT
        and unit.sources is not None
        and passes.holds(unit.check, scope=SOURCE_CANDIDATE)
        and unit.sources.available(project.context)
    )


def action(selection: Selection, *, proven: bool) -> Action:
    if proven:
        return "recorded"
    return "unproven" if selection.mode == "verify" else "run"


def selected(
    selection: Selection, *, scopes: Sequence[Scoped]
) -> FrozenList[str] | None:
    unrecorded = FrozenList(
        scoped.scope for scoped in scopes if scoped.action == "run"
    )
    runs = selection.mode == "run" and (bool(unrecorded) or not scopes)
    return unrecorded if runs else None


def declared_status(verdict: Verdict) -> Status:
    match verdict.status:
        case Skipped(reason=Reason(fix=str()) as reason):
            return Failed(reason=reason)
        case status:
            return status


def credited(verdict: Verdict, *, scope: str) -> Verdict:
    own = verdict.owned.get(scope)
    if isinstance(verdict.status, Failed) and scope in verdict.passed:
        return Verdict(status=Passed(), findings=own or FrozenList())
    return replace(verdict, findings=own) if own is not None else verdict


def unchanged(
    check: str,
    *,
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
    *,
    scopes: Sequence[str],
    before: Mapping[tuple[str, str], str],
    after: Mapping[tuple[str, str], str],
) -> FrozenList[tuple[str, str]]:
    kept = unchanged(
        check, scopes=(*scopes, SOURCE_CANDIDATE), before=before, after=after
    )
    return FrozenList(
        (place, key)
        for scope in scopes
        if scope in kept
        for place in (scope, *FOLLOWING.get(scope, FrozenList()))
        if (key := kept.get(place)) is not None
    )


def settled_decision(action: Action) -> Recorded | Unproven | None:
    match action:
        case "recorded":
            return Recorded()
        case "unproven":
            return Unproven()
        case "run" | "declared":
            return None
        case _:
            assert_never(action)


def settled_checks(
    project: Project, *, name: str, scopes: Sequence[Scoped]
) -> FrozenList[UnitResult]:
    return FrozenList(
        CheckResult(
            language=project.language,
            unit=name,
            scope=scoped.scope,
            key=scoped.key,
            decision=decision,
            findings=(),
        )
        for scoped in scopes
        if (decision := settled_decision(scoped.action)) is not None
    )


def settled_suite(
    project: Project, *, name: str, scoped: Scoped
) -> FrozenList[UnitResult]:
    decision = settled_decision(scoped.action)
    if decision is None:
        return FrozenList()
    return FrozenList((
        SuiteResult(
            language=project.language,
            unit=name,
            scope=scoped.scope,
            key=scoped.key,
            decision=decision,
            findings=(),
        ),
    ))


def declared_check(
    project: Project, *, unit: Unit, verdict: Verdict
) -> Planned[Unit]:
    result = CheckResult(
        language=project.language,
        unit=unit.check,
        scope=PROJECT,
        key=None,
        decision=Judged(status=declared_status(verdict)),
        findings=FrozenList(verdict.findings),
    )
    return Planned(
        declared=unit,
        scopes=FrozenList((
            Scoped(scope=PROJECT, key=None, action="declared"),
        )),
        results=FrozenList((result,)),
        selected=None,
    )


def planned_check(
    selection: Selection, *, project: Project, passes: Passes, unit: Unit
) -> Planned[Unit]:
    if isinstance(unit.run, Verdict):
        return declared_check(project, unit=unit, verdict=unit.run)
    names = (
        (PROJECT,)
        if unit.scope == "project"
        else unit.packages or project.members
    )
    scopes = FrozenList(
        Scoped(
            scope=scope,
            key=passes.key(unit.check, scope=scope),
            action=action(
                selection,
                proven=known(project, passes=passes, unit=unit, scope=scope),
            ),
        )
        for scope in names
    )
    return Planned(
        declared=unit,
        scopes=scopes,
        results=settled_checks(project, name=unit.check, scopes=scopes),
        selected=selected(selection, scopes=scopes),
    )


def planned_suite(
    selection: Selection, *, project: Project, passes: Passes, suite: Suite
) -> Planned[Suite]:
    scoped = Scoped(
        scope=suite.name,
        key=passes.key(SUITE, scope=suite.name),
        action=action(selection, proven=passes.holds(SUITE, scope=suite.name)),
    )
    scopes = FrozenList((scoped,))
    return Planned(
        declared=suite,
        scopes=scopes,
        results=settled_suite(project, name=suite.name, scoped=scoped),
        selected=selected(selection, scopes=scopes),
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
        for result in results_of(planned)
        if isinstance(result.decision, Unproven) and result.key is None
    )


def explanation(reason: Reason | None) -> str:
    return reason.text if reason is not None else "no reason given"


def fix_of(reason: Reason | None) -> str:
    fix = reason.fix if reason is not None else None
    return fix or "repair what the unit names, then verify again"


def results_of(
    planned: Sequence[Planned[Unit] | Planned[Suite]],
) -> FrozenList[UnitResult]:
    return FrozenList(result for unit in planned for result in unit.results)


def failed_reason(decision: Decision) -> FrozenList[Reason | None]:
    match decision:
        case Judged(status=Failed(reason=reason)):
            return FrozenList((reason,))
        case Judged() | LoggedRun() | Recorded() | Unproven():
            return FrozenList()
        case _:
            assert_never(decision)


def undecided(
    planned: Sequence[Planned[Unit] | Planned[Suite]],
) -> FrozenList[str]:
    return FrozenList(
        (
            f"{result.unit} failed without running, so no recorded pass can"
            f" prove it: {explanation(reason)}; fix: {fix_of(reason)}"
        )
        for result in results_of(planned)
        for reason in failed_reason(result.decision)
    )


def unplanned(
    planned: Sequence[Planned[Unit] | Planned[Suite]],
) -> FrozenList[str]:
    return unkeyed(planned) + undecided(planned)


def plan(
    selection: Selection,
    *,
    project: Project,
    units: Sequence[Unit],
    passes: Passes,
) -> Plan:
    errors = selection_errors(selection, project=project, units=units)
    if errors:
        return Plan(errors=errors)
    checks = FrozenList(
        planned_check(selection, project=project, passes=passes, unit=unit)
        for unit in units
        if chosen(selection, unit=unit)
    )
    suites = FrozenList(
        planned_suite(selection, project=project, passes=passes, suite=suite)
        for suite in chosen_suites(selection, suites=project.suites.entries)
    )
    if selection.mode == "verify" and (errors := unplanned((*checks, *suites))):
        return Plan(errors=errors)
    return Plan(checks=checks, suites=suites)


def handed(unit: Unit, *, selected: Sequence[str]) -> FrozenList[str]:
    return FrozenList() if unit.scope == "project" else FrozenList(selected)


def run_scopes(scopes: Sequence[Scoped]) -> FrozenList[Scoped]:
    return FrozenList(
        scoped for scoped in scopes if scoped.action == "run"
    ) or FrozenList((Scoped(scope=PROJECT, key=None, action="run"),))
