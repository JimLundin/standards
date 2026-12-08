import os
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path
lazy from collections.abc import Callable, Iterator, Sequence

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.base.values import Verdict
from checks.plan.budget import CEILING, budget_of, over_budget, plan_lines, took
from checks.plan.declaration import Command
from checks.plan.results import (
    RunResult,
    UnitResult,
    at_least,
    exit_code,
    run_status,
)
from checks.plan.selection import (
    SUITE,
    Passes,
    Plan,
    Scoped,
    affected,
    chosen_suites,
    chosen_units,
    credited,
    declared_status,
    plan,
    planned_check,
    planned_suite,
    recordable,
    selection_errors,
)
from checks.plan.suites import argv
from checks.plan.units import PROJECT, SOURCE_CANDIDATE
from checks.plan.verdicts import explained
from checks.plan.verification import exit_code as plan_exit_code
from checks.plan.verification import projected
from checks.runtime import durations, notes
from checks.runtime.budget import OverBudgetError, bounded
from checks.runtime.git import repository
from checks.runtime.keying import context_of, declared, keyed
from checks.runtime.stream import answer, emit
lazy from checks.plan.declaration import Context, Sources, Step, Unit
lazy from checks.plan.results import Kind, Status
lazy from checks.plan.selection import Selection
lazy from checks.plan.suites import Suite
lazy from checks.runtime.git import Repository
lazy from checks.runtime.keying import Declared, Keyed
lazy from checks.runtime.notes import Failure
lazy from checks.runtime.package import Run

type Keys = FrozenOrderedDict[tuple[str, str], str]
type Probe = Callable[[str, FrozenOrderedDict[str, str]], bool]

PASSING: FrozenOrderedSet[Status] = FrozenOrderedSet(("passed", "flaky"))
UNSTORED = "passes not stored"
UNFETCHED = (
    "could not fetch recorded passes; fix: give this checkout access to"
    " origin's refs/notes/checks"
)
UNREAD = (
    "could not read recorded passes; fix: verify in a Git worktree whose"
    " refs/notes/checks is a notes ref"
)


@dataclass(frozen=True, slots=True)
class Host:
    environment: FrozenOrderedDict[str, str]
    interpreter: str | None
    clock: Callable[[], float]
    present: Probe
    execute: Callable[[Command, str], int]
    write: Callable[[str], object]
    tell: Callable[[str], object]
    ceiling: int = CEILING


@dataclass(frozen=True, slots=True)
class Session:
    run: Run
    host: Host
    declared: Declared
    repo: Repository | None
    recorded: FrozenOrderedSet[str]
    durations: Path


@dataclass(frozen=True, slots=True)
class Lookup:
    keys: FrozenList[str] | None = field(default_factory=FrozenList)
    fetched: bool = True


@dataclass(frozen=True, slots=True)
class State:
    keyed: Keyed
    errors: FrozenList[str]
    statuses: FrozenList[Status] = field(default_factory=FrozenList)
    written: FrozenList[str] = field(default_factory=FrozenList)
    lasted: FrozenOrderedDict[str, int] = field(
        default_factory=FrozenOrderedDict
    )


@dataclass(frozen=True, slots=True)
class Ran:
    verdict: Verdict
    log: str | None = None
    seconds: float | None = None


@dataclass(frozen=True, slots=True)
class Reached:
    kind: Kind
    name: str
    check: str
    scopes: FrozenList[Scoped]
    sources: Sources | None = None


def log_of(context: Context, name: str) -> str:
    return str(Path(context.logs, f"{name}.log"))


def logged(log: str) -> str:
    return Path(log).read_bytes().decode(errors="replace")


def missing_of(host: Host, command: Command) -> str | None:
    program, *_ = command.argv
    located = (
        program
        if Path(program).name == program
        else str(Path(command.cwd, program))
    )
    return None if host.present(located, command.env) else program


def commanded(host: Host, context: Context, name: str, command: Command) -> Ran:
    missing = missing_of(host, command)
    if missing is not None:
        return Ran(
            Verdict("skipped", f"{missing} not installed", f"install {missing}")
        )
    log = log_of(context, name)
    started = host.clock()
    status = host.execute(command, log)
    verdict = Verdict("passed" if status == 0 else "failed")
    return Ran(explained(verdict, logged(log)), log, host.clock() - started)


def stepped(
    host: Host, context: Context, name: str, step: Step, selected: Sequence[str]
) -> Ran:
    log = log_of(context, name)
    Path(log).touch()
    started = host.clock()
    verdict = step(context, FrozenList(selected))
    if verdict.status == "skipped":
        return Ran(verdict)
    return Ran(explained(verdict, logged(log)), log, host.clock() - started)


def executed(
    host: Host, context: Context, unit: Unit, selected: Sequence[str]
) -> Ran:
    match unit.run:
        case Command() as command:
            placed = replace(
                command,
                env=host.environment | command.env,
                cwd=str(Path(context.project, command.cwd)),
            )
            return commanded(host, context, unit.check, placed)
        case Verdict() as verdict:
            return Ran(verdict)
        case step:
            return stepped(host, context, unit.check, step, selected)


def suite_command(host: Host, context: Context, suite: Suite) -> Command:
    pinned = host.environment | context.pins
    path = pinned.get("PATH", "")
    env = (
        pinned | {"PATH": f"{host.interpreter}{os.pathsep}{path}"}
        if host.interpreter
        else pinned
    )
    return Command(argv(suite, context.pins), env, context.project)


def budgeted(
    session: Session,
    state: State,
    name: str,
    log: str,
    attempt: Callable[[], Ran],
) -> Ran:
    budget = budget_of(state.lasted.get(name), session.host.ceiling)
    started = session.host.clock()
    try:
        with bounded(budget):
            return attempt()
    except OverBudgetError:
        seconds = session.host.clock() - started
        told = over_budget(round(seconds), budget, log)
        return Ran(Verdict("failed", told), log, seconds)


def timed(session: Session, state: State, reached: Reached, ran: Ran) -> State:
    if ran.seconds is None or ran.verdict.status not in PASSING:
        return state
    lasted = took(state.lasted, reached.name, ran.seconds)
    durations.remember(session.durations, lasted)
    return replace(state, lasted=lasted)


def result(
    session: Session, reached: Reached, ran: Ran, scoped: Scoped
) -> UnitResult:
    verdict = credited(ran.verdict, scoped.scope)
    return UnitResult(
        language=session.run.package.language,
        kind=reached.kind,
        unit=reached.name,
        scope=scoped.scope,
        key=scoped.key,
        status=declared_status(verdict, strict=session.run.selection.strict),
        reason=verdict.reason,
        fix=verdict.fix,
        log=ran.log,
        seconds=ran.seconds,
        findings=tuple(verdict.findings),
    )


def sources_proven(reached: Reached, fresh: Keyed) -> bool:
    return reached.sources is not None and reached.sources.proven(
        fresh.project.context
    )


def passes_of(
    session: Session,
    reached: Reached,
    scopes: Sequence[str],
    before: Keys,
    fresh: Keyed,
) -> Iterator[tuple[str, str]]:
    language = session.run.package.language
    return (
        (key, f"{language} {reached.check} {scope}")
        for scope, key in recordable(reached.check, scopes, before, fresh.keys)
        if scope != SOURCE_CANDIDATE or sources_proven(reached, fresh)
    )


def remembered(
    session: Session, state: State, reached: Reached, scopes: Sequence[str]
) -> State:
    before = state.keyed.keys
    if not scopes or not before or session.repo is None:
        return state
    fresh = keyed(session.run, session.declared, context_of(session.run))
    kept = notes.record(
        session.repo, passes_of(session, reached, scopes, before, fresh)
    )
    return replace(
        state,
        keyed=fresh,
        errors=state.errors + fresh.errors,
        written=state.written + kept,
    )


def reported(
    session: Session, state: State, results: Sequence[UnitResult]
) -> State:
    for told in results:
        emit(session.host.write, told)
    return replace(
        state,
        statuses=state.statuses + FrozenList(told.status for told in results),
    )


def concluded(
    session: Session, state: State, reached: Reached, ran: Ran
) -> State:
    results = FrozenList(
        result(session, reached, ran, scoped) for scoped in reached.scopes
    )
    passed = FrozenList(
        told.scope for told in results if told.status in PASSING
    )
    told = reported(session, timed(session, state, reached, ran), results)
    return remembered(session, told, reached, passed)


def passes(session: Session, state: State) -> Passes:
    return Passes(state.keyed.keys, session.recorded)


def run_scopes(scopes: Sequence[Scoped]) -> FrozenList[Scoped]:
    return FrozenList(
        scoped for scoped in scopes if scoped.action == "run"
    ) or FrozenList((Scoped(PROJECT, None, "run"),))


def checked(session: Session, state: State, unit: Unit) -> State:
    project = state.keyed.project
    planned = planned_check(
        session.run.selection, project, passes(session, state), unit
    )
    told = reported(session, state, planned.results)
    if planned.selected is None:
        return told
    selected = FrozenList() if unit.scope == "project" else planned.selected
    ran = budgeted(
        session,
        told,
        unit.check,
        log_of(project.context, unit.check),
        partial(executed, session.host, project.context, unit, selected),
    )
    reached = Reached(
        "check",
        unit.check,
        unit.check,
        run_scopes(planned.scopes),
        unit.sources,
    )
    return concluded(session, told, reached, ran)


def suited(session: Session, state: State, suite: Suite) -> State:
    project = state.keyed.project
    planned = planned_suite(
        session.run.selection, project, passes(session, state), suite
    )
    told = reported(session, state, planned.results)
    if planned.selected is None:
        return told
    command = suite_command(session.host, project.context, suite)
    ran = budgeted(
        session,
        told,
        suite.name,
        log_of(project.context, suite.name),
        partial(commanded, session.host, project.context, suite.name, command),
    )
    reached = Reached("suite", suite.name, SUITE, planned.scopes)
    return concluded(session, told, reached, ran)


def through(session: Session, state: State) -> State:
    after = state
    for unit in chosen_units(session.run.selection, session.declared.units):
        after = checked(session, after, unit)
    for suite in chosen_suites(session.run.selection, after.keyed.project):
        after = suited(session, after, suite)
    return after


def complained(host: Host, failed: Failure | None, prefix: str = "") -> None:
    if failed is not None:
        told = f"{prefix}{failed.operation} failed: {failed.diagnostic}\n"
        _ = host.tell(told)


def fetched(repo: Repository | None, host: Host, *, lookup: bool) -> Lookup:
    if repo is None:
        return Lookup(None)
    failed = notes.fetch(repo, absent_ok=True)
    complained(host, failed)
    return Lookup(
        notes.lookup(repo) if lookup else FrozenList(), fetched=failed is None
    )


def unread(found: Lookup, selection: Selection) -> FrozenList[str]:
    if selection.mode != "verify-plan":
        return FrozenList()
    return FrozenList(
        message
        for missing, message in (
            (not found.fetched, UNFETCHED),
            (found.keys is None, UNREAD),
        )
        if missing
    )


def stored(session: Session, state: State) -> Failure | None:
    repo = session.repo
    folder = session.host.environment.get(notes.BUNDLES)
    return notes.kept(repo, folder) if state.written and repo else None


def finished(session: Session, state: State) -> int:
    complained(session.host, stored(session, state), f"{UNSTORED}: ")
    status = run_status(state.statuses, state.errors)
    emit(
        session.host.write,
        RunResult(
            session.run.selection.tier,
            status,
            tuple(state.errors),
            session.run.logs,
        ),
    )
    return exit_code(status)


def surveyed(session: Session, state: State) -> Plan:
    if state.errors:
        return Plan(errors=state.errors)
    return plan(
        session.run.selection,
        state.keyed.project,
        session.declared.units,
        passes(session, state),
    )


def warned(session: Session, errors: Sequence[str]) -> None:
    for error in errors:
        _ = session.host.tell(f"{error}\n")


def listed(session: Session, state: State, planned: Plan) -> int:
    warned(session, planned.errors)
    for name in affected(state.keyed.project, planned):
        _ = session.host.write(f"{name}\n")
    return exit_code(run_status((), planned.errors))


def told_plan(
    session: Session, state: State, planned: Plan, tell: Callable[[str], object]
) -> None:
    lines = plan_lines(
        session.run.selection.tier, planned, state.lasted, session.host.ceiling
    )
    _ = tell("".join(f"{line}\n" for line in lines))


def planned_lines(session: Session, state: State, planned: Plan) -> int:
    warned(session, planned.errors)
    told_plan(session, state, planned, session.host.write)
    return exit_code(run_status((), planned.errors))


def announced(session: Session, state: State) -> State:
    if at_least(session.run.selection.tier, "step"):
        told_plan(session, state, surveyed(session, state), session.host.tell)
    return state


def dry(session: Session, state: State) -> int:
    planned = surveyed(session, state)
    results = FrozenList(
        result
        for unit in (*planned.checks, *planned.suites)
        for result in unit.results
    )
    match session.run.selection.mode:
        case "verify-plan":
            warned(session, planned.errors)
            answered = projected(results, planned.errors)
            answer(session.host.write, answered)
            return plan_exit_code(answered.status)
        case "affected":
            return listed(session, state, planned)
        case "plan":
            return planned_lines(session, state, planned)
        case _:
            checked = replace(state, errors=planned.errors)
            return finished(session, reported(session, checked, results))


def carried(session: Session, state: State) -> State:
    errors = state.errors + selection_errors(
        session.run.selection, state.keyed.project, session.declared.units
    )
    if errors:
        return replace(state, errors=errors)
    return through(session, announced(session, state))


def run(started: Run, host: Host) -> int:
    repo = repository(started.project)
    found = fetched(repo, host, lookup=started.selection.lookup)
    context = context_of(started)
    kept = durations.location(repo, started.project, started.package.language)
    session = Session(
        started,
        host,
        declared(started, context),
        repo,
        FrozenOrderedSet(found.keys or ()),
        kept,
    )
    initial = keyed(started, session.declared, context)
    state = State(
        initial,
        unread(found, started.selection) + initial.errors,
        lasted=durations.remembered(kept),
    )
    if started.selection.mode == "run":
        return finished(session, carried(session, state))
    return dry(session, state)
