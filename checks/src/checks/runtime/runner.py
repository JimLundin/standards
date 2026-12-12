from contextlib import nullcontext
from dataclasses import field, replace
from functools import partial, reduce
from os import pathsep
from pathlib import Path
from typing import Final, Protocol, assert_never, final
lazy from collections.abc import Callable, Iterator, Mapping, Sequence

from std.collections import FrozenList, FrozenOrderedDict, FrozenOrderedSet
from std.record import record
from std.result import Err, Ok, Result

from checks.base.values import (
    Failed,
    Flaky,
    Passed,
    Reason,
    Skipped,
    Verdict,
    status_name,
)
from checks.plan.budget import CEILING, budget_of, lasted_after, over_budget
from checks.plan.command_checks import argv
from checks.plan.declaration import (
    Command,
    ProgramLookup,
    UnreadableError,
    Whole,
    program_path,
)
from checks.plan.digests import SOURCE_CANDIDATE
from checks.plan.results import (
    PASSING,
    CheckResult,
    CommandCheckResult,
    Judged,
    LanguageCheckResult,
    Logged,
    LoggedRun,
    Unproven,
    exit_code,
    run_status,
    status_of,
)
from checks.plan.selection import (
    COMMAND_CHECK,
    Passes,
    Plan,
    Scoped,
    chosen_checks,
    chosen_command_checks,
    credited,
    declared_status,
    handed,
    plan,
    planned_check,
    planned_command_check,
    recordable,
    run_scopes,
    selection_errors,
)
from checks.plan.verdicts import explained, verdict_of
from checks.runtime import durations, notes, pool, process
from checks.runtime.budget import OverBudgetError, bounded
from checks.runtime.git import repository
from checks.runtime.keying import context_of, declared, keyed
from checks.runtime.stream import RunResult, check_line, emit
lazy from checks.base.git_index import GitFailure
lazy from checks.plan.command_checks import CommandCheck
lazy from checks.plan.declaration import (
    Check,
    Context,
    Sources,
    Tools,
    WholeStep,
)
lazy from checks.plan.results import Status
lazy from checks.plan.selection import Mode
lazy from checks.runtime.git import Repository
lazy from checks.runtime.keying import Declared, Keyed
lazy from checks.runtime.notes import Failure
lazy from checks.runtime.package import Run

type Keys = FrozenOrderedDict[tuple[str, str], str]

UNSTORED: Final = "passes not stored"
UNFETCHED: Final = (
    "could not fetch recorded passes; fix: give this checkout access to"
    " origin's refs/notes/checks"
)
UNREAD: Final = (
    "could not read recorded passes; fix: verify in a Git worktree whose"
    " refs/notes/checks is a notes ref"
)


def unkept(failure: GitFailure) -> str:
    return (
        f"no pass is recorded: {failure.message}; fix: run the checks in a"
        " Git worktree\n"
    )


@final
@record
class Host:
    interpreter: str | None
    clock: Callable[[], float]
    write: Callable[[str], object]
    tell: Callable[[str], object]
    ceiling: int = CEILING


@final
@record
class Session:
    run: Run
    host: Host
    declared: Declared
    repo: Result[Repository, GitFailure]
    recorded: FrozenOrderedSet[str]
    durations: Path


@final
@record
class Remote:
    folder: str
    mode: Mode
    environment: Mapping[str, str]
    tools: Tools
    tell: Callable[[str], object]


@final
@record
class Lookup:
    keys: FrozenList[str] | None = field(default_factory=FrozenList)
    fetched: bool = True


@final
@record
class State:
    keyed: Keyed
    errors: FrozenList[str]
    statuses: FrozenList[Status] = field(default_factory=FrozenList)
    written: FrozenList[str] = field(default_factory=FrozenList)
    lasted: FrozenOrderedDict[str, int] = field(
        default_factory=FrozenOrderedDict
    )


@final
@record
class Ran:
    verdict: Verdict
    logged: Logged | None = None


@final
@record
class CheckReached:
    name: str
    scopes: FrozenList[Scoped]
    sources: Sources | None


@final
@record
class CommandCheckReached:
    name: str
    scopes: FrozenList[Scoped]


type Reached = CheckReached | CommandCheckReached


@final
@record
class Batch:
    name: str
    selected: FrozenList[str]
    scopes: FrozenList[Scoped]


def result_of(
    reached: Reached,
) -> type[LanguageCheckResult | CommandCheckResult]:
    match reached:
        case CheckReached():
            return LanguageCheckResult
        case CommandCheckReached():
            return CommandCheckResult
        case _:
            assert_never(reached)


def check_of(reached: Reached) -> str:
    match reached:
        case CheckReached(name=name):
            return name
        case CommandCheckReached():
            return COMMAND_CHECK
        case _:
            assert_never(reached)


def log_of(context: Context, *, name: str) -> str:
    return str(Path(context.logs, f"{name}.log"))


def logged(log: str) -> str:
    return Path(log).read_bytes().decode(errors="replace")


def missing_of(context: Context, *, command: Command) -> str | None:
    program, *_ = command.argv
    found = context.tools.locate(
        ProgramLookup(program=program_path(command), environment=command.env)
    )
    return None if found else program


def commanded(
    host: Host, *, context: Context, name: str, command: Command
) -> Ran:
    missing = missing_of(context, command=command)
    if missing is not None:
        return Ran(
            verdict=Verdict(
                status=Skipped(
                    reason=Reason(
                        text=f"{missing} not installed",
                        fix=f"install {missing}",
                    )
                )
            )
        )
    log = log_of(context, name=name)
    started = host.clock()
    status = process.logged(context.tools, command=command, log=log)
    verdict = verdict_of(status)
    return Ran(
        verdict=explained(verdict, log=logged(log)),
        logged=Logged(log=log, seconds=host.clock() - started),
    )


def stepped(host: Host, *, context: Context, name: str, run: WholeStep) -> Ran:
    log = log_of(context, name=name)
    Path(log).touch()
    started = host.clock()
    verdict = run(context)
    match verdict.status:
        case Skipped():
            return Ran(verdict=verdict)
        case Passed() | Failed() | Flaky():
            return Ran(
                verdict=explained(verdict, log=logged(log)),
                logged=Logged(log=log, seconds=host.clock() - started),
            )
        case _:
            assert_never(verdict.status)


def executed(
    host: Host, *, context: Context, check: Check, selected: Sequence[str]
) -> Ran:
    started = host.clock()
    try:
        return attempted(host, context=context, check=check, selected=selected)
    except UnreadableError as unreadable:
        return Ran(
            verdict=Verdict(status=Failed(reason=Reason(text=str(unreadable)))),
            logged=Logged(
                log=log_of(context, name=check.name),
                seconds=host.clock() - started,
            ),
        )


def attempted(
    host: Host, *, context: Context, check: Check, selected: Sequence[str]
) -> Ran:
    match check.run:
        case Command() as command:
            placed = replace(
                command,
                env=context.environment | command.env,
                cwd=str(Path(context.project, command.cwd)),
            )
            return commanded(
                host, context=context, name=check.name, command=placed
            )
        case Verdict() as verdict:
            return Ran(verdict=verdict)
        case Whole(run=run):
            return stepped(host, context=context, name=check.name, run=run)
        case step:
            return stepped(
                host,
                context=context,
                name=check.name,
                run=partial(step, selected=FrozenList(selected)),
            )


def pinned_command(
    host: Host, *, context: Context, check: CommandCheck
) -> Command:
    pinned = context.environment | context.pins.versions()
    path = pinned.get("PATH", "")
    env = (
        pinned
        | FrozenOrderedDict({"PATH": f"{host.interpreter}{pathsep}{path}"})
        if host.interpreter
        else pinned
    )
    return Command(
        argv=argv(check, pins=context.pins), env=env, cwd=context.project
    )


def budgeted(
    session: Session,
    *,
    state: State,
    name: str,
    log: str,
    attempt: Callable[[], Ran],
) -> Ran:
    budget = budget_of(state.lasted.get(name), ceiling=session.host.ceiling)
    started = session.host.clock()
    try:
        with bounded(budget):
            return attempt()
    except OverBudgetError:
        seconds = session.host.clock() - started
        told = over_budget(round(seconds), budget=budget, log=log)
        return Ran(
            verdict=Verdict(status=Failed(reason=Reason(text=told))),
            logged=Logged(log=log, seconds=seconds),
        )


def timed(session: Session, *, state: State, name: str, ran: Ran) -> State:
    seconds = ran.logged.seconds if ran.logged is not None else None
    status = status_name(ran.verdict.status)
    lasted = lasted_after(
        state.lasted, name=name, seconds=seconds, status=status
    )
    if lasted is None:
        return state
    durations.remember(session.durations, lasted=lasted)
    return replace(state, lasted=lasted)


def result(
    session: Session, *, reached: Reached, ran: Ran, scoped: Scoped
) -> CheckResult:
    verdict = credited(ran.verdict, scope=scoped.scope)
    status = declared_status(verdict)
    return result_of(reached)(
        language=session.run.package.language,
        check=reached.name,
        scope=scoped.scope,
        key=scoped.key,
        decision=(
            LoggedRun(status=status, logged=ran.logged)
            if ran.logged is not None
            else Judged(status=status)
        ),
        findings=FrozenList(verdict.findings),
    )


def sources_proven(reached: Reached, *, fresh: Keyed) -> bool:
    match reached:
        case CheckReached(sources=Sources() as sources):
            return sources.proven(fresh.project.context)
        case CheckReached() | CommandCheckReached():
            return False
        case _:
            assert_never(reached)


def passes_of(
    session: Session,
    *,
    reached: Reached,
    scopes: Sequence[str],
    before: Keys,
    fresh: Keyed,
) -> Iterator[tuple[str, str]]:
    language = session.run.package.language
    check = check_of(reached)
    return (
        (key, f"{language} {check} {scope}")
        for scope, key in recordable(
            check, scopes=scopes, before=before, after=fresh.keys
        )
        if scope != SOURCE_CANDIDATE or sources_proven(reached, fresh=fresh)
    )


def remembered(
    session: Session, *, state: State, reached: Reached, scopes: Sequence[str]
) -> State:
    before = state.keyed.keys
    repo = session.repo
    if not scopes or not before or isinstance(repo, Err):
        return state
    fresh = keyed(
        session.run, declared=session.declared, context=context_of(session.run)
    )
    kept = notes.record(
        repo.value,
        message=f"{session.run.package.language} {check_of(reached)}",
        passes=passes_of(
            session, reached=reached, scopes=scopes, before=before, fresh=fresh
        ),
    )
    return replace(
        state,
        keyed=fresh,
        errors=state.errors + fresh.errors,
        written=state.written + kept,
    )


def reported(
    session: Session, *, state: State, results: Sequence[CheckResult]
) -> State:
    for told in results:
        emit(session.host.write, record=check_line(told))
    return replace(
        state,
        statuses=state.statuses
        + FrozenList(status_of(told.decision) for told in results),
    )


def concluded(
    session: Session, *, state: State, reached: Reached, ran: Ran, timing: str
) -> State:
    results = FrozenList(
        result(session, reached=reached, ran=ran, scoped=scoped)
        for scoped in reached.scopes
    )
    passed = FrozenList(
        told.scope for told in results if status_of(told.decision) in PASSING
    )
    told = reported(
        session,
        state=timed(session, state=state, name=timing, ran=ran),
        results=results,
    )
    return remembered(session, state=told, reached=reached, scopes=passed)


def passes(session: Session, *, state: State) -> Passes:
    return Passes(keys=state.keyed.keys, recorded=session.recorded)


def checked(state: State, check: Check, *, session: Session) -> State:
    project = state.keyed.project
    planned = planned_check(
        session.run.selection,
        project=project,
        passes=passes(session, state=state),
        check=check,
    )
    told = reported(session, state=state, results=planned.results)
    if planned.selected is None:
        return told
    slots = pool.slots(session.run.environment)
    claim = pool.granted(slots, owned=1) if check.parallel else nullcontext(1)
    with claim as jobs:
        return reduce(
            partial(
                batch_checked,
                session=session,
                check=check,
                context=replace(project.context, jobs=jobs),
            ),
            batches(check, selected=planned.selected, scopes=planned.scopes),
            told,
        )


def batches(
    check: Check, *, selected: Sequence[str], scopes: Sequence[Scoped]
) -> FrozenList[Batch]:
    handed_over = handed(check, selected=selected)
    running = run_scopes(scopes)
    if not check.separate or not handed_over:
        return FrozenList((
            Batch(name=check.name, selected=handed_over, scopes=running),
        ))
    return FrozenList(
        Batch(
            name=f"{check.name} {scoped.scope}",
            selected=FrozenList((scoped.scope,)),
            scopes=FrozenList((scoped,)),
        )
        for scoped in running
    )


def batch_checked(
    state: State,
    batch: Batch,
    *,
    session: Session,
    check: Check,
    context: Context,
) -> State:
    ran = budgeted(
        session,
        state=state,
        name=batch.name,
        log=log_of(context, name=check.name),
        attempt=partial(
            executed,
            session.host,
            context=context,
            check=check,
            selected=batch.selected,
        ),
    )
    reached = CheckReached(
        name=check.name, scopes=batch.scopes, sources=check.sources
    )
    return concluded(
        session, state=state, reached=reached, ran=ran, timing=batch.name
    )


def command_checked(
    state: State, check: CommandCheck, *, session: Session
) -> State:
    project = state.keyed.project
    planned = planned_command_check(
        session.run.selection,
        project=project,
        passes=passes(session, state=state),
        check=check,
    )
    told = reported(session, state=state, results=planned.results)
    if planned.selected is None:
        return told
    command = pinned_command(session.host, context=project.context, check=check)
    ran = budgeted(
        session,
        state=told,
        name=check.name,
        log=log_of(project.context, name=check.name),
        attempt=partial(
            commanded,
            session.host,
            context=project.context,
            name=check.name,
            command=command,
        ),
    )
    reached = CommandCheckReached(name=check.name, scopes=planned.scopes)
    return concluded(
        session, state=told, reached=reached, ran=ran, timing=check.name
    )


def through(session: Session, *, state: State) -> State:
    checks = chosen_checks(
        session.run.selection, checks=session.declared.checks
    )
    after_checks = reduce(partial(checked, session=session), checks, state)
    command_checks = after_checks.keyed.project.command_checks.entries
    return reduce(
        partial(command_checked, session=session),
        chosen_command_checks(
            session.run.selection, command_checks=command_checks
        ),
        after_checks,
    )


def complained(
    tell: Callable[[str], object], *, failed: Failure | None, prefix: str = ""
) -> None:
    if failed is None:
        return
    _ = tell(f"{prefix}{failed.operation} failed: {failed.diagnostic}\n")


def unstored(repo: Repository, *, remote: Remote) -> int:
    if not notes.unpushed(repo):
        return 0
    failed = notes.push(
        repo, environment=remote.environment, tools=remote.tools
    )
    if failed is None:
        return 0
    complained(remote.tell, failed=failed, prefix=f"{UNSTORED}: ")
    for key in notes.unpushed(repo):
        _ = remote.tell(f"{UNSTORED}: {key} {notes.described(repo, key=key)}\n")
    return 2


class Conclude(Protocol):
    def __call__(self, *, unfetched: Failure | None) -> int: ...


def synced(remote: Remote, *, launch: Conclude) -> int:
    found = repository(remote.folder)
    if isinstance(found, Err):
        return launch(unfetched=None)
    repo = found.value
    failed = notes.fetch(
        repo, environment=remote.environment, absent_ok=True, tools=remote.tools
    )
    complained(remote.tell, failed=failed)
    status = launch(unfetched=failed)
    if remote.mode != "run":
        return status
    return max(status, unstored(repo, remote=remote))


def unread(found: Lookup, *, run: Run) -> FrozenList[str]:
    if run.selection.mode != "verify":
        return FrozenList()
    return FrozenList(
        message
        for missing, message in (
            (not found.fetched, UNFETCHED),
            (found.keys is None, UNREAD),
        )
        if missing
    )


def finished(session: Session, *, state: State) -> int:
    status = run_status(state.statuses, errors=state.errors)
    emit(
        session.host.write,
        record=RunResult(
            status=status,
            errors=FrozenList(state.errors),
            logs=session.run.logs,
        ),
    )
    return exit_code(status)


def surveyed(session: Session, *, state: State) -> Plan:
    if state.errors:
        return Plan(errors=state.errors)
    return plan(
        session.run.selection,
        project=state.keyed.project,
        checks=session.declared.checks,
        passes=passes(session, state=state),
    )


def unproven(
    errors: Sequence[str], *, results: Sequence[CheckResult]
) -> FrozenList[str]:
    return FrozenList((
        *(f"{error}\n" for error in errors),
        *(
            f"no pass for {result.check} in {result.scope} at key {result.key}\n"
            for result in results
            if isinstance(result.decision, Unproven)
        ),
    ))


def verified(session: Session, *, state: State) -> int:
    planned = surveyed(session, state=state)
    results = FrozenList(
        result
        for check in (*planned.checks, *planned.command_checks)
        for result in check.results
    )
    for line in unproven(planned.errors, results=results):
        _ = session.host.tell(line)
    checked = replace(state, errors=planned.errors)
    return finished(
        session, state=reported(session, state=checked, results=results)
    )


def carried(session: Session, *, state: State) -> State:
    if errors := state.errors + selection_errors(
        session.run.selection,
        project=state.keyed.project,
        checks=session.declared.checks,
    ):
        return replace(state, errors=errors)
    return through(session, state=state)


def run(started: Run, *, host: Host, unfetched: Failure | None = None) -> int:
    repo = repository(started.project)
    found = (
        Lookup(keys=notes.lookup(repo.value), fetched=unfetched is None)
        if isinstance(repo, Ok)
        else Lookup(keys=None)
    )
    context = context_of(started)
    kept = durations.location(repo, run=started)
    session = Session(
        run=started,
        host=host,
        declared=declared(started, context=context),
        repo=repo,
        recorded=FrozenOrderedSet(found.keys or ()),
        durations=kept,
    )
    initial = keyed(started, declared=session.declared, context=context)
    if initial.unkeyed is not None and started.selection.mode == "run":
        _ = host.tell(unkept(initial.unkeyed))
    state = State(
        keyed=initial,
        errors=unread(found, run=started) + initial.errors,
        lasted=durations.remembered(kept),
    )
    if started.selection.mode == "run":
        return finished(session, state=carried(session, state=state))
    return verified(session, state=state)
