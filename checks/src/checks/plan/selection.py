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
from checks.plan.command_checks import CommandCheck, CommandChecks
from checks.plan.declaration import Check, Context
from checks.plan.digests import PROJECT, SOURCE_CANDIDATE
from checks.plan.results import (
    CheckResult,
    CommandCheckResult,
    Decision,
    Judged,
    LanguageCheckResult,
    LoggedRun,
    Recorded,
    Unproven,
)

type Mode = Literal["run", "verify"]
type Action = Literal["run", "recorded", "unproven", "declared"]
type Stage = Literal["fast", "slow", "all"]

COMMAND_CHECK: Final = "command"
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
    command_checks: CommandChecks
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
class Planned[T: (Check, CommandCheck)]:
    declared: T
    scopes: FrozenList[Scoped]
    results: FrozenList[CheckResult]
    selected: FrozenList[str] | None


@final
@record
class Plan:
    checks: FrozenList[Planned[Check]] = field(default_factory=FrozenList)
    command_checks: FrozenList[Planned[CommandCheck]] = field(
        default_factory=FrozenList
    )
    errors: FrozenList[str] = field(default_factory=FrozenList)


def stages_of(mode: Mode) -> FrozenList[Stage]:
    match mode:
        case "run":
            return FrozenList(("fast", "slow"))
        case "verify":
            return FrozenList(("all",))
        case _:
            assert_never(mode)


def chosen(selection: Selection, *, check: Check) -> bool:
    named = selection.checks is None or check.name in selection.checks
    slow = check.name in TESTING
    return named and selection.stage in {"all", "slow" if slow else "fast"}


def chosen_command_checks(
    selection: Selection, *, command_checks: Sequence[CommandCheck]
) -> FrozenList[CommandCheck]:
    return (
        FrozenList(command_checks)
        if selection.stage != "fast"
        else FrozenList()
    )


def chosen_checks(
    selection: Selection, *, checks: Sequence[Check]
) -> FrozenList[Check]:
    return FrozenList(
        check for check in checks if chosen(selection, check=check)
    )


def selection_errors(
    selection: Selection, *, project: Project, checks: Sequence[Check]
) -> FrozenList[str]:
    offered = FrozenList(check.name for check in checks)
    return FrozenList((
        *project.command_checks.problems,
        *(
            (
                f"the part names the check {name}, which {project.language}"
                f" has none of; fix: name one of {', '.join(offered)}"
            )
            for name in selection.checks or ()
            if name not in offered
        ),
    ))


def known(
    project: Project, *, passes: Passes, check: Check, scope: str
) -> bool:
    return passes.holds(check.name, scope=scope) or (
        scope == PROJECT
        and check.sources is not None
        and passes.holds(check.name, scope=SOURCE_CANDIDATE)
        and check.sources.available(project.context)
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
) -> FrozenList[CheckResult]:
    return FrozenList(
        LanguageCheckResult(
            language=project.language,
            check=name,
            scope=scoped.scope,
            key=scoped.key,
            decision=decision,
            findings=(),
        )
        for scoped in scopes
        if (decision := settled_decision(scoped.action)) is not None
    )


def settled_command_check(
    project: Project, *, name: str, scoped: Scoped
) -> FrozenList[CheckResult]:
    decision = settled_decision(scoped.action)
    if decision is None:
        return FrozenList()
    return FrozenList((
        CommandCheckResult(
            language=project.language,
            check=name,
            scope=scoped.scope,
            key=scoped.key,
            decision=decision,
            findings=(),
        ),
    ))


def declared_check(
    project: Project, *, check: Check, verdict: Verdict
) -> Planned[Check]:
    result = LanguageCheckResult(
        language=project.language,
        check=check.name,
        scope=PROJECT,
        key=None,
        decision=Judged(status=declared_status(verdict)),
        findings=FrozenList(verdict.findings),
    )
    return Planned(
        declared=check,
        scopes=FrozenList((
            Scoped(scope=PROJECT, key=None, action="declared"),
        )),
        results=FrozenList((result,)),
        selected=None,
    )


def planned_check(
    selection: Selection, *, project: Project, passes: Passes, check: Check
) -> Planned[Check]:
    if isinstance(check.run, Verdict):
        return declared_check(project, check=check, verdict=check.run)
    names = (
        (PROJECT,)
        if check.scope == "project"
        else check.packages or project.members
    )
    scopes = FrozenList(
        Scoped(
            scope=scope,
            key=passes.key(check.name, scope=scope),
            action=action(
                selection,
                proven=known(project, passes=passes, check=check, scope=scope),
            ),
        )
        for scope in names
    )
    return Planned(
        declared=check,
        scopes=scopes,
        results=settled_checks(project, name=check.name, scopes=scopes),
        selected=selected(selection, scopes=scopes),
    )


def planned_command_check(
    selection: Selection,
    *,
    project: Project,
    passes: Passes,
    check: CommandCheck,
) -> Planned[CommandCheck]:
    scoped = Scoped(
        scope=check.name,
        key=passes.key(COMMAND_CHECK, scope=check.name),
        action=action(
            selection, proven=passes.holds(COMMAND_CHECK, scope=check.name)
        ),
    )
    scopes = FrozenList((scoped,))
    return Planned(
        declared=check,
        scopes=scopes,
        results=settled_command_check(project, name=check.name, scoped=scoped),
        selected=selected(selection, scopes=scopes),
    )


def unkeyed(
    planned: Sequence[Planned[Check] | Planned[CommandCheck]],
) -> FrozenList[str]:
    return FrozenList(
        (
            f"could not determine the key of {result.scope} for"
            f" {result.check}; fix: plan in a Git worktree, where each"
            " check has a key"
        )
        for result in results_of(planned)
        if isinstance(result.decision, Unproven) and result.key is None
    )


def explanation(reason: Reason | None) -> str:
    return reason.text if reason is not None else "no reason given"


def fix_of(reason: Reason | None) -> str:
    fix = reason.fix if reason is not None else None
    return fix or "repair what the check names, then verify again"


def results_of(
    planned: Sequence[Planned[Check] | Planned[CommandCheck]],
) -> FrozenList[CheckResult]:
    return FrozenList(result for check in planned for result in check.results)


def failed_reason(decision: Decision) -> FrozenList[Reason | None]:
    match decision:
        case Judged(status=Failed(reason=reason)):
            return FrozenList((reason,))
        case Judged() | LoggedRun() | Recorded() | Unproven():
            return FrozenList()
        case _:
            assert_never(decision)


def undecided(
    planned: Sequence[Planned[Check] | Planned[CommandCheck]],
) -> FrozenList[str]:
    return FrozenList(
        (
            f"{result.check} failed without running, so no recorded pass can"
            f" prove it: {explanation(reason)}; fix: {fix_of(reason)}"
        )
        for result in results_of(planned)
        for reason in failed_reason(result.decision)
    )


def unplanned(
    planned: Sequence[Planned[Check] | Planned[CommandCheck]],
) -> FrozenList[str]:
    return unkeyed(planned) + undecided(planned)


def plan(
    selection: Selection,
    *,
    project: Project,
    checks: Sequence[Check],
    passes: Passes,
) -> Plan:
    errors = selection_errors(selection, project=project, checks=checks)
    if errors:
        return Plan(errors=errors)
    planned = FrozenList(
        planned_check(selection, project=project, passes=passes, check=check)
        for check in checks
        if chosen(selection, check=check)
    )
    command_checks = FrozenList(
        planned_command_check(
            selection, project=project, passes=passes, check=check
        )
        for check in chosen_command_checks(
            selection, command_checks=project.command_checks.entries
        )
    )
    if selection.mode == "verify" and (
        errors := unplanned((*planned, *command_checks))
    ):
        return Plan(errors=errors)
    return Plan(checks=planned, command_checks=command_checks)


def handed(check: Check, *, selected: Sequence[str]) -> FrozenList[str]:
    return FrozenList() if check.scope == "project" else FrozenList(selected)


def run_scopes(scopes: Sequence[Scoped]) -> FrozenList[Scoped]:
    return FrozenList(
        scoped for scoped in scopes if scoped.action == "run"
    ) or FrozenList((Scoped(scope=PROJECT, key=None, action="run"),))
