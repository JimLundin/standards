import os
from dataclasses import dataclass, field, replace
from pathlib import Path
lazy from collections.abc import Callable, Iterator, Sequence

from ordered import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.plan.declaration import Command, Verdict
from checks.plan.results import RunResult, UnitResult, exit_code, run_status
from checks.plan.selection import (
    SUITE,
    Passes,
    Plan,
    Scoped,
    affected,
    chosen,
    chosen_suites,
    declared_status,
    plan,
    planned_check,
    planned_suite,
    selection_errors,
)
from checks.plan.units import PROJECT, SOURCE_CANDIDATE
from checks.plan.verification import exit_code as plan_exit_code
from checks.plan.verification import projected
from checks.runtime import notes
from checks.runtime.git import repository
from checks.runtime.keying import context_of, declared, keyed
from checks.runtime.process import SHELL
from checks.runtime.stream import answer, emit
lazy from checks.plan.declaration import Context, Sources, Step, Unit
lazy from checks.plan.results import Kind, Status
lazy from checks.plan.selection import Selection
lazy from checks.plan.suites import Suite
lazy from checks.runtime.git import Repository
lazy from checks.runtime.keying import Declared, Keyed, Run

type Keys = FrozenOrderedDict[tuple[str, str], str]
type Probe = Callable[[str, FrozenOrderedDict[str, str]], bool]

PASSING: FrozenOrderedSet[Status] = FrozenOrderedSet(("passed", "flaky"))
UNPUSHED = "passes not pushed to origin"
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
    python: str | None
    clock: Callable[[], float]
    present: Probe
    resolved: Probe
    execute: Callable[[Command, str], int]
    write: Callable[[str], object]
    tell: Callable[[str], object]


@dataclass(frozen=True, slots=True)
class Session:
    run: Run
    host: Host
    declared: Declared
    repo: Repository | None
    recorded: FrozenOrderedSet[str]


@dataclass(frozen=True, slots=True)
class Lookup:
    keys: FrozenList[str] | None = field(default_factory=FrozenList)
    fetched: bool = True


@dataclass(frozen=True, slots=True)
class State:
    keyed: Keyed
    errors: FrozenList[str]
    statuses: FrozenList[Status] = field(default_factory=FrozenList)
    wrote: bool = False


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


def commanded(
    host: Host,
    context: Context,
    name: str,
    command: Command,
    missing: str | None,
) -> Ran:
    if missing is not None:
        return Ran(
            Verdict("skipped", f"{missing} not installed", f"install {missing}")
        )
    log = log_of(context, name)
    started = host.clock()
    status = host.execute(command, log)
    verdict = Verdict("passed" if status == 0 else "failed")
    return Ran(verdict, log, host.clock() - started)


def stepped(
    host: Host, context: Context, name: str, step: Step, selected: Sequence[str]
) -> Ran:
    log = log_of(context, name)
    Path(log).touch()
    started = host.clock()
    verdict = step(context, FrozenList(selected))
    if verdict.status == "skipped":
        return Ran(verdict)
    return Ran(verdict, log, host.clock() - started)


def executed(
    host: Host, context: Context, unit: Unit, selected: Sequence[str]
) -> Ran:
    match unit.run:
        case Command() as command:
            program, *_ = command.argv
            placed = replace(
                command,
                env=host.environment | command.env,
                cwd=str(Path(context.project, command.cwd)),
            )
            missing = None if host.present(program, placed.env) else program
            return commanded(host, context, unit.check, placed, missing)
        case Verdict() as verdict:
            return Ran(verdict)
        case step:
            return stepped(host, context, unit.check, step, selected)


def suite_command(host: Host, context: Context, suite: Suite) -> Command:
    path = host.environment.get("PATH", "")
    env = (
        host.environment | {"PATH": f"{host.python}{os.pathsep}{path}"}
        if host.python
        else host.environment
    )
    return Command(
        FrozenList((SHELL, "-c", suite.command)), env, context.project
    )


def program_of(command: str) -> str:
    return next((word for word in command.split() if "=" not in word), SHELL)


def missing_of(host: Host, command: Command, program: str) -> str | None:
    if not host.present(SHELL, command.env):
        return SHELL
    return None if host.resolved(program, command.env) else program


def result(
    session: Session, reached: Reached, ran: Ran, scoped: Scoped
) -> UnitResult:
    verdict = ran.verdict
    credited = verdict.status == "failed" and scoped.scope in verdict.passed
    return UnitResult(
        language=session.run.gate.language,
        kind=reached.kind,
        unit=reached.name,
        scope=scoped.scope,
        key=scoped.key,
        status="passed"
        if credited
        else declared_status(verdict, ci=session.run.selection.ci),
        reason=None if credited else verdict.reason,
        fix=None if credited else verdict.fix,
        log=ran.log,
        seconds=ran.seconds,
        findings=() if credited else tuple(verdict.findings),
    )


def source_pass(
    session: Session, reached: Reached, before: Keys, fresh: Keyed
) -> Iterator[tuple[str, str]]:
    place = (reached.check, SOURCE_CANDIDATE)
    key = fresh.keys.get(place)
    if (
        reached.sources is not None
        and key is not None
        and key == before.get(place)
        and reached.sources.proven(fresh.project.context)
    ):
        language = session.run.gate.language
        yield key, f"{language} {reached.check} {SOURCE_CANDIDATE}"


def passes_of(
    session: Session,
    reached: Reached,
    credited: Sequence[str],
    before: Keys,
    fresh: Keyed,
) -> Iterator[tuple[str, str]]:
    for scope in credited:
        place = (reached.check, scope)
        key = fresh.keys.get(place)
        if key is None or key != before.get(place):
            continue
        yield key, f"{session.run.gate.language} {reached.check} {scope}"
        if scope == PROJECT:
            yield from source_pass(session, reached, before, fresh)


def remembered(
    session: Session, state: State, reached: Reached, credited: Sequence[str]
) -> State:
    before = state.keyed.keys
    if not credited or not before or session.repo is None:
        return state
    fresh = keyed(session.run, session.declared, context_of(session.run))
    kept = notes.record(
        session.repo, passes_of(session, reached, credited, before, fresh)
    )
    return replace(
        state,
        keyed=fresh,
        errors=state.errors + fresh.errors,
        wrote=state.wrote or bool(kept),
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
    credited = FrozenList(
        told.scope for told in results if told.status in PASSING
    )
    told = reported(session, state, results)
    return remembered(session, told, reached, credited)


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
    ran = executed(session.host, project.context, unit, selected)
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
    missing = missing_of(session.host, command, program_of(suite.command))
    ran = commanded(session.host, project.context, suite.name, command, missing)
    reached = Reached("suite", suite.name, SUITE, planned.scopes)
    return concluded(session, told, reached, ran)


def through(session: Session, state: State) -> State:
    after = state
    for unit in session.declared.units:
        if chosen(session.run.selection, unit):
            after = checked(session, after, unit)
    for suite in chosen_suites(session.run.selection, after.keyed.project):
        after = suited(session, after, suite)
    return after


def fetched(repo: Repository | None, host: Host, *, lookup: bool) -> Lookup:
    if repo is None:
        return Lookup(None)
    failed = notes.fetch(repo, absent_ok=True)
    if failed is not None:
        _ = host.tell(f"{failed.operation} failed: {failed.diagnostic}\n")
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


def finished(session: Session, state: State) -> int:
    failed = notes.push(session.repo) if state.wrote and session.repo else None
    if failed is not None:
        told = f"{UNPUSHED}: {failed.operation} failed: {failed.diagnostic}\n"
        _ = session.host.tell(told)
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
            warned(session, planned.errors)
            for name in affected(state.keyed.project, planned):
                _ = session.host.write(f"{name}\n")
            return exit_code("error" if planned.errors else "passed")
        case _:
            checked = replace(state, errors=planned.errors)
            return finished(session, reported(session, checked, results))


def carried(session: Session, state: State) -> State:
    errors = state.errors + selection_errors(
        session.run.selection, state.keyed.project, session.declared.units
    )
    if errors:
        return replace(state, errors=errors)
    return through(session, state)


def run(started: Run, host: Host) -> int:
    repo = repository(started.project)
    found = fetched(repo, host, lookup=started.selection.lookup)
    context = context_of(started)
    session = Session(
        started,
        host,
        declared(started, context),
        repo,
        FrozenOrderedSet(found.keys or ()),
    )
    initial = keyed(started, session.declared, context)
    state = State(initial, unread(found, started.selection) + initial.errors)
    if started.selection.mode == "run":
        return finished(session, carried(session, state))
    return dry(session, state)
