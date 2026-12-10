from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import replace
from functools import partial
from glob import escape
from hashlib import sha256
from importlib.resources import files
from pathlib import Path
from posixpath import basename, relpath
from sys import stdlib_module_names
from typing import Final, Unpack, assert_never, final

from checks.base import ast_grep
from checks.base.git_index import project_entries
from checks.base.imports import Module, source
from checks.base.schema import InvalidInputError, JsonValue, valid
from checks.base.sides import LANGUAGES, language_of, side_of
from checks.base.values import Finding, Outcome, Verdict, posix, required
from checks.gates.judging import (
    exceptions_at,
    read,
    ruled,
    texts,
    told,
    undecoded,
)
from checks.gates.shared import (
    NO_UVX,
    SCC,
    ConfigReads,
    Scan,
    Standard,
    ast_grep_report,
    duplication,
    into,
    policed,
    repository_units,
    volume,
)
from checks.gates.shared import files as indexed
from checks.plan.declaration import Command, Rule, Unit
from checks.plan.units import digest, fingerprint
from checks.plan.verdicts import FAILED, NOT_STARTED, exited, stopped
from checks.runtime import schemas
from checks.runtime.decoder import decode_json, decode_toml, validate
from checks.runtime.markup import decode_xml
from checks.runtime.package import Package, Readers
from checks.runtime.process import appended, invoked, removed
from checks.runtime.runner import log_of
from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
from standards_runtime.records import record
from standards_runtime.results import Err, Ok
lazy from checks.base.git_index import Entry, Snapshot
lazy from checks.base.schema import Records, Wanted
lazy from checks.base.sides import Side
lazy from checks.plan.declaration import Context, Selected
lazy from checks.plan.tools import Tool
lazy from checks.runtime.package import Project
lazy from checks.runtime.schemas import Kinds

from standards_python.gates import unused
from standards_python.gates.lexing import reworded_keys
from standards_python.gates.sourced import (
    PYPROJECT,
    Manifest,
    SourceJudge,
    checked,
    declared_exceptions,
    pyproject_at,
    sourced,
)
from standards_python.gates.workspace import (
    dependencies,
    pure,
    purity_inputs,
    python_inputs,
)
from standards_python.rules import (
    banned,
    immutability,
    policy,
    purity,
    pyproject,
    vendor_calls,
)
from standards_python.rules import structure as structure_rule
from standards_python.rules.catalog import GUARDED_VENDOR_CALLS
from standards_python.rules.dependencies import (
    called_side,
    dependent_use,
    entry_points,
    folder_of,
    manifest_folders,
    own_callers,
    python_entries,
)
from standards_python.rules.drift import (
    CONFIG,
    PYTHON,
    PYTHON_STANDARD,
    RULES_CONFIG,
    RULES_CORE_CONFIG,
    RULES_FOLDER,
    python_drift,
    python_wanted,
)
from standards_python.rules.mutmut import (
    MutmutJudgement,
    MutmutMetadata,
    MutmutRun,
    judge_mutmut,
    module_findings,
    mutant_diffs,
    mutant_metadata,
    mutant_patterns,
    mutmut_outcome,
    passing_modules,
)
from standards_python.rules.pyproject import Pyproject, load_pyproject
from standards_python.rules.python_commands import (
    conftests,
    import_linter,
    release_arguments,
)
from standards_python.rules.reach import Located, located, reached
from standards_python.rules.tool_config import RuffFinding as StaleFinding
from standards_python.rules.tool_config import (
    RuffRun,
    basedpyright_config,
    ruff_config,
    ruff_stale,
)
from standards_python.rules.tool_output import (
    Diagnostic,
    RuffFinding,
    diagnostics_of,
    failures,
    lint_outcome,
    reported,
    ruff_findings,
    type_findings,
)
from standards_python.rules.vulture import pairs_tests
lazy from standards_python.rules.dependencies import Use

KINDS: Final[Kinds] = schemas.KINDS | FrozenOrderedDict((
    schemas.declared(pyproject.PYPROJECT, kind=Pyproject),
))
HOME: Final = Path(str(files("standards_python"))).as_posix()
PACKAGE: Final = "packages/python/src/standards_python"
PROFILE: Final = FrozenList((f"{PACKAGE}/{PYTHON_STANDARD}",))
READS: Final = ConfigReads(
    exceptions=FrozenList((*PROFILE, f"{PACKAGE}/{RULES_FOLDER}/**")),
    rules=FrozenList((
        f"{PACKAGE}/{CONFIG}/rules/**",
        f"{PACKAGE}/{CONFIG}/rules-core/**",
    )),
)
STANDARD_POLICY: Final = Standard(
    configuration=replace(PYTHON, home=HOME),
    drift=python_drift,
    wanted=python_wanted,
    readers=Readers(
        parse=policy.parse,
        findings=policy.findings,
        suppressions=policy.suppressions,
    ),
)


def known(wanted: Sequence[Wanted]) -> Records:
    return schemas.known(KINDS, wanted=wanted)


def staged(want: schemas.Want) -> Records:
    return schemas.staged(KINDS, want=want)


LOCK: Final = "uv.lock"
CONTRACTS: Final = ".importlinter"
NO_LOCK: Final = Verdict(status="skipped", reason="no uv.lock")
NO_UV: Final = Verdict(
    status="skipped", reason="uv not installed", fix="install uv"
)
NO_FORK: Final = Verdict(
    status="skipped",
    reason="mutmut needs os.fork",
    fix="run it on Linux, macOS or WSL",
)
UV_RUN: Final = FrozenList(("uv", "run", "--frozen", "-q"))
FORK: Final = "import os; os.fork"
ENVIRONMENT: Final = "import sys; print(sys.executable)"
MUTMUT_SHELL: Final = (
    "import sys; from mutmut.configuration import config;"
    " given = sys.argv[1:]; split = given.index('--');"
    " config().do_not_mutate.extend(given[:split]);"
    " from mutmut.__main__ import cli; cli(['run', *given[split + 1:]])"
)
MUTMUT_DIFFS: Final = (
    "import json, sys; from pathlib import Path;"
    " from mutmut.mutation.diff_apply import get_diff_for_mutant as diff;"
    " metas = {path: Path(f'mutants/{path}.meta') for path in sys.argv[1:]};"
    " [Path(f'mutants/{path}.diffs').write_text(json.dumps({"
    "key: diff(key, path=path)"
    " for key in json.loads(meta.read_text())['exit_code_by_key']}))"
    " for path, meta in metas.items() if meta.is_file()]"
)
NOTHING_MATCHES: Final = b"Filtered for specific mutants, but nothing matches"


@final
@record
class Sides:
    files: FrozenList[str]
    sources: FrozenList[str]
    tests: FrozenList[str]


def sides_of(context: Context) -> Sides:
    found = FrozenList(
        (side, entry.path)
        for entry in project_entries(context.snapshot)
        if language_of(entry.path) == "python" and (side := side_of(entry.path))
    )
    return Sides(
        files=FrozenList(path for _, path in found),
        sources=FrozenList(path for side, path in found if side == "sources"),
        tests=FrozenList(path for side, path in found if side == "tests"),
    )


def holds(context: Context, *, name: str, text: bytes) -> bool:
    found = Path(context.project, name)
    return found.is_file() and text in found.read_bytes()


def configured(context: Context, *, section: str) -> bool:
    found = Path(context.project, PYPROJECT)
    return found.is_file() and any(
        line.startswith(section)
        for line in found.read_bytes().decode(errors="replace").splitlines()
    )


def workspace(context: Context) -> str:
    found = invoked(context, argv=("uv", "workspace", "dir"))
    root = found.stdout.decode().strip()
    return root if found.status == 0 and root else context.project


def lock_of(context: Context) -> Path:
    own = Path(context.project, LOCK)
    return own if own.is_file() else Path(workspace(context), LOCK)


def locked(context: Context) -> bool:
    return lock_of(context).is_file()


def workspace_lock(context: Context) -> str:
    lock = lock_of(context)
    if lock.parent == Path(context.project) or not lock.is_file():
        return ""
    return sha256(lock.read_bytes()).hexdigest()


STANDARD: Final = Path(HOME, PYTHON_STANDARD).as_posix()


def ruff_of(context: Context) -> FrozenList[str]:
    return FrozenList((
        "uvx",
        "-q",
        f"ruff@{required(context.pins, key='RUFF')}",
    ))


def config_line(
    context: Context, *, shell: Sequence[str] = (), excepted: bool = True
) -> str:
    declared = declared_exceptions(context.project)
    entries = declared.entries if excepted else ()
    return ruff_config(entries, shell=shell, skipped=declared.skipped)


def ruff_base(context: Context) -> FrozenList[str]:
    if configured(context, section="[tool.ruff"):
        return FrozenList()
    return FrozenList(("--config", STANDARD))


def executed(context: Context, *, check: str, argv: Sequence[str]) -> int:
    return appended(context, argv=argv, log=log_of(context, name=check))


def formatted(context: Context, **_: Unpack[Selected]) -> Verdict:
    try:
        excepted = config_line(context)
    except InvalidInputError as error:
        return undecoded(context, check="format", error=error)
    status = executed(
        context,
        check="format",
        argv=(
            *ruff_of(context),
            "format",
            *ruff_base(context),
            "--config",
            excepted,
            "--check",
            ".",
        ),
    )
    return exited(status, missing=NO_UVX)


def logged_text(context: Context, *, name: str) -> str:
    return Path(context.logs, name).read_bytes().decode()


def stale_ruff(
    context: Context, *, defaults: str, sources: Sequence[str]
) -> Outcome | Verdict:
    probe = FrozenList((
        *ruff_of(context),
        "check",
        *ruff_base(context),
        "--config",
        defaults,
    ))
    files = into(
        context,
        check="lint",
        name="ruff-files",
        argv=(*probe, "--show-files", "."),
    )
    if files:
        return FAILED
    status = into(
        context,
        check="lint",
        name="ruff-findings.json",
        argv=(*probe, "--output-format=json", "."),
    )
    if status > 1:
        return FAILED
    ran = RuffRun(
        files=logged_text(context, name="ruff-files"),
        report=decode_json(
            logged_text(context, name="ruff-findings.json"),
            schema=list[StaleFinding],
        ),
        cwd=context.project,
    )
    return ruff_stale(
        ran, tracked=sources, exceptions=exceptions_at(context.project)
    )


def linted(
    context: Context, *, sources: Sequence[str], **_: Unpack[Selected]
) -> Verdict:
    try:
        shell = purity.shell_paths(pyproject_at(context.project), paths=sources)
        excepted = config_line(context, shell=shell)
        defaults = config_line(context, shell=shell, excepted=False)
    except InvalidInputError as error:
        return undecoded(context, check="lint", error=error)
    status = into(
        context,
        check="lint",
        name="ruff.json",
        argv=(
            *ruff_of(context),
            "check",
            *ruff_base(context),
            "--config",
            excepted,
            "--output-format=json",
            ".",
        ),
    )
    stop = stopped(status, missing=NO_UVX, failure=FAILED, tolerated=1)
    if stop is not None:
        return stop
    try:
        found = ruff_findings(
            decode_json(
                logged_text(context, name="ruff.json"), schema=list[RuffFinding]
            ),
            root=context.project,
        )
        stale = (
            stale_ruff(context, defaults=defaults, sources=sources)
            if defaults != excepted
            else Outcome()
        )
    except InvalidInputError as error:
        return undecoded(context, check="lint", error=error)
    if isinstance(stale, Verdict):
        return stale
    return told(
        context,
        check="lint",
        outcome=lint_outcome(found, status=status, stale=stale),
    )


def types_config(context: Context) -> str | None:
    if configured(context, section="[tool.basedpyright]"):
        return PYPROJECT
    root = Path(context.project).as_posix()
    path = STANDARD
    try:
        found = basedpyright_config(
            path,
            pyproject=decode_toml(
                Path(path).read_text("utf-8"), schema=Pyproject
            ),
            extra_paths=(f"{root}/src", root),
        )
    except InvalidInputError as error:
        return types_unread(context, problem=str(error))
    match found:
        case Ok(value=config):
            _ = Path(context.logs, "pyrightconfig.json").write_text(
                f"{config}\n", encoding="utf-8"
            )
            return Path(context.logs).as_posix()
        case Err(error=unconfigured):
            return types_unread(context, problem=unconfigured.message)
        case _:
            assert_never(found)


def types_unread(context: Context, *, problem: str) -> None:
    _ = Path(log_of(context, name="types")).write_text(
        f"types: {problem}\n", encoding="utf-8"
    )


def typed(
    context: Context, *, files: Sequence[str], **_: Unpack[Selected]
) -> Verdict:
    config = types_config(context)
    if config is None:
        return FAILED
    probe = into(
        context,
        check="types",
        name="environment",
        argv=("uv", "run", "--frozen", "-q", "python", "-c", ENVIRONMENT),
    )
    if probe == NOT_STARTED:
        return NO_UV
    if probe:
        return FAILED
    status = into(
        context,
        check="types",
        name="basedpyright.json",
        argv=(
            "uvx",
            "-q",
            f"basedpyright@{required(context.pins, key='BASEDPYRIGHT')}",
            "--project",
            config,
            "--pythonpath",
            logged_text(context, name="environment").strip(),
            "--outputjson",
            *files,
        ),
    )
    if status == NOT_STARTED:
        return NO_UVX
    try:
        report = decode_json(
            logged_text(context, name="basedpyright.json"),
            schema=Mapping[str, JsonValue],
        )
        found = type_findings(
            validate(diagnostics_of(report), schema=list[Diagnostic]),
            root=context.project,
        )
    except InvalidInputError as error:
        return undecoded(context, check="types", error=error)
    return told(context, check="types", outcome=reported(found, status=status))


def types(context: Context, *, files: Sequence[str]) -> Unit:
    return Unit(
        check="types",
        scope="project",
        run=partial(typed, files=files) if locked(context) else NO_LOCK,
        tools=FrozenList(("BASEDPYRIGHT",)),
        config=PROFILE,
    )


def thorough(context: Context) -> FrozenList[str]:
    candidates = FrozenList(
        Path(context.project, path)
        for path in conftests(project_entries(context.snapshot))
    )
    return release_arguments(
        FrozenList(
            found.read_bytes().decode(errors="replace")
            for found in candidates
            if found.is_file()
        )
    )


def failed_tests(context: Context, *, check: str, report: Path) -> Verdict:
    try:
        found = (
            failures(
                context.project,
                report=decode_xml(report.read_bytes().decode(errors="replace")),
            )
            if report.is_file()
            else FrozenList[Finding]()
        )
    except InvalidInputError as error:
        return undecoded(context, check=check, error=error)
    return Verdict(status="failed", findings=found)


def pytested(
    context: Context,
    *,
    check: str,
    runner: Sequence[str],
    arguments: Sequence[str],
) -> Verdict | None:
    report = Path(context.logs, f"{check}.xml")
    report.unlink(missing_ok=True)
    status = executed(
        context,
        check=check,
        argv=(
            *UV_RUN,
            "python",
            "-m",
            *runner,
            "pytest",
            "-q",
            *arguments,
            f"--junitxml={report.as_posix()}",
            "-o",
            "junit_family=xunit1",
        ),
    )
    if status == NOT_STARTED:
        return NO_UV
    if status:
        return failed_tests(context, check=check, report=report)
    return None


def measured(context: Context, **_: Unpack[Selected]) -> Verdict:
    failed = pytested(
        context,
        check="test",
        runner=("coverage", "run", "-m"),
        arguments=thorough(context),
    )
    if failed is not None:
        return failed
    status = executed(
        context,
        check="test",
        argv=(*UV_RUN, "python", "-m", "coverage", "report"),
    )
    return Verdict(status="passed" if status == 0 else "failed")


def tests(context: Context) -> FrozenList[Unit]:
    if not locked(context):
        return FrozenList((Unit(check="test", scope="project", run=NO_LOCK),))
    return FrozenList((Unit(check="test", scope="project", run=measured),))


def survived(
    context: Context, *, modules: Sequence[str], log: Path
) -> MutmutJudgement:
    ran = MutmutRun(
        log=read(context.project, path=log.as_posix()) or "",
        metadata=FrozenOrderedDict(
            (path, decode_json(text, schema=MutmutMetadata))
            for path, text in texts(
                context.project, paths=map(mutant_metadata, modules)
            ).items()
        ),
        reworded=FrozenOrderedSet(
            key
            for text in texts(
                context.project, paths=map(mutant_diffs, modules)
            ).values()
            for key in reworded_keys(
                valid(decode_json(text, schema=Mapping[str, str]))
            )
        ),
    )
    return judge_mutmut(
        ran, paths=modules, exceptions=exceptions_at(context.project)
    )


def mutation_verdict(
    context: Context, *, judged: MutmutJudgement, modules: Sequence[str]
) -> Verdict:
    return replace(
        told(context, check="mutation", outcome=mutmut_outcome(judged)),
        passed=passing_modules(judged, modules=modules),
        owned=module_findings(judged, modules=modules),
    )


def shell_only(context: Context, *, sources: Sequence[str]) -> FrozenList[str]:
    cores = purity.core_modules(pyproject_at(context.project))
    return FrozenList(
        path for path in sources if purity.in_shell(path, cores=cores)
    )


def mutmut_run(
    shell: Sequence[str], *, modules: Sequence[str], jobs: int
) -> FrozenList[str]:
    names = ("--max-children", str(jobs), *mutant_patterns(modules))
    if not shell:
        return FrozenList((*UV_RUN, "mutmut", "run", *names))
    patterns = FrozenList(map(escape, shell))
    return FrozenList((
        *UV_RUN,
        "python",
        "-c",
        MUTMUT_SHELL,
        *patterns,
        "--",
        *names,
    ))


def mutated(
    context: Context, *, sources: Sequence[str], selected: Sequence[str]
) -> Verdict:
    try:
        shell = shell_only(context, sources=sources)
    except InvalidInputError as error:
        return undecoded(context, check="mutation", error=error)
    probe = executed(
        context, check="mutation", argv=(*UV_RUN, "python", "-c", FORK)
    )
    stop = stopped(probe, missing=NO_UV, failure=NO_FORK)
    if stop is not None:
        return stop
    removed(Path(context.project, "mutants").as_posix())
    run_log = Path(context.logs, "mutmut-run")
    status = appended(
        context,
        argv=mutmut_run(shell, modules=selected, jobs=context.jobs),
        log=str(run_log),
    )
    return mutants_judged(
        context, shell=shell, selected=selected, status=status, run_log=run_log
    )


def mutants_judged(
    context: Context,
    *,
    shell: Sequence[str],
    selected: Sequence[str],
    status: int,
    run_log: Path,
) -> Verdict:
    told_run = run_log.read_bytes()
    with Path(log_of(context, name="mutation")).open("ab") as log:
        _ = log.write(told_run)
    if NOTHING_MATCHES in told_run:
        return Verdict(status="passed")
    if status:
        return FAILED
    mutable = FrozenList(path for path in selected if path not in shell)
    diffed = executed(
        context,
        check="mutation",
        argv=(*UV_RUN, "python", "-c", MUTMUT_DIFFS, *mutable),
    )
    if diffed:
        return FAILED
    try:
        judged = survived(context, modules=mutable, log=run_log)
    except InvalidInputError as error:
        return undecoded(context, check="mutation", error=error)
    return mutation_verdict(context, judged=judged, modules=selected)


def own_modules(context: Context, *, paths: Sequence[str]) -> Iterator[Module]:
    for path, text in texts(context.project, paths=paths).items():
        yield Module(path=path, origin=source(path), text=text)


def dependency_modules(
    context: Context, *, taken: Snapshot
) -> FrozenList[Module]:
    return located(
        taken.root,
        found=FrozenList(
            Located(
                folder=folder,
                path=entry.path,
                text=read(taken.root, path=entry.path),
            )
            for folder in dependency_folders(context, taken=taken)
            for entry in python_entries(taken, folder=folder, side="sources")
        ),
    )


def reach_inputs(
    context: Context,
) -> FrozenOrderedDict[str, FrozenList[str]] | None:
    taken = context.snapshot
    if taken is None:
        return None
    found = sides_of(context)
    try:
        modules = FrozenList((
            *own_modules(context, paths=found.files),
            *dependency_modules(context, taken=taken),
        ))
    except InvalidInputError:
        return None
    return reached(modules, sources=found.sources, tests=found.tests)


def mutation(context: Context, *, sources: Sequence[str]) -> FrozenList[Unit]:
    if not sources:
        return FrozenList()
    return FrozenList((
        Unit(
            check="mutation",
            scope="modules",
            run=partial(mutated, sources=sources)
            if locked(context)
            else NO_LOCK,
            packages=FrozenList(sources),
            reached=reach_inputs,
            parallel=True,
        ),
    ))


STANDARD_MODULES: Final = FrozenList(sorted(stdlib_module_names))


def guarded(context: Context, *, files: Sequence[str]) -> Outcome:
    root = context.project
    return vendor_calls.run(
        pyproject_at(root),
        sources=texts(root, paths=files),
        exceptions=declared_exceptions(root),
        standard=STANDARD_MODULES,
    )


RULES: Final[FrozenOrderedDict[str, Rule[SourceJudge]]] = FrozenOrderedDict({
    "immutability": Rule(judge=partial(sourced, judge=immutability.run)),
    "purity": Rule(judge=pure, inputs=purity_inputs),
    "structure": Rule(judge=partial(sourced, judge=structure_rule.run)),
    GUARDED_VENDOR_CALLS: Rule(judge=guarded),
})


def rule_unit(check: str, *, row: Rule[SourceJudge], found: Sides) -> Unit:
    return Unit(
        check=check,
        scope=row.scope,
        run=partial(checked, check=check, judge=row.judge, files=found.files),
        inputs=row.inputs,
    )


def rule_scans(files: Sequence[str], *, context: Context) -> FrozenList[Scan]:
    return FrozenList((
        Scan(
            config=Path(HOME, RULES_CONFIG).as_posix(), files=FrozenList(files)
        ),
        Scan(
            config=Path(HOME, RULES_CORE_CONFIG).as_posix(),
            files=purity.core_paths(pyproject_at(context.project), paths=files),
        ),
    ))


def scanned(
    context: Context, *, files: Sequence[str], **_: Unpack[Selected]
) -> Verdict:
    report = ast_grep_report(context, scans=rule_scans(files, context=context))
    if isinstance(report, Verdict):
        return report
    return ruled(
        context,
        check="rules",
        judge=lambda: banned.run(
            report,
            sources=texts(context.project, paths=files),
            exceptions=declared_exceptions(context.project),
            records=known(ast_grep.wanted(report)),
            standard=STANDARD_MODULES,
        ),
    )


def dependency_folders(context: Context, *, taken: Snapshot) -> FrozenList[str]:
    root = Path(taken.root).resolve()
    return FrozenList(
        found.relative_to(root).as_posix() or "."
        for dependency in dependencies(context)
        if (found := dependency.resolve()).is_relative_to(root)
    )


def dependents(
    taken: Snapshot, *, folder: str, name: str
) -> Iterator[tuple[str, Use]]:
    for dependent in manifest_folders(taken, folder=folder):
        declared = pyproject_at(Path(taken.root, dependent).as_posix())
        if use := dependent_use(
            declared, dependent=dependent, folder=folder, name=name
        ):
            yield dependent, use


def caller_entries(context: Context, *, side: Side) -> FrozenList[Entry]:
    taken = context.snapshot
    if taken is None:
        return FrozenList()
    folder = folder_of(taken)
    name = load_pyproject(pyproject_at(context.project)).project.name
    return FrozenList((
        *own_callers(taken, side=side),
        *(
            entry
            for found in dependency_folders(context, taken=taken)
            for entry in python_entries(taken, folder=found, side="sources")
        ),
        *(
            entry
            for found, use in dependents(taken, folder=folder, name=name)
            for entry in python_entries(
                taken, folder=found, side=called_side(use)
            )
        ),
    ))


def callers(context: Context, *, side: Side) -> FrozenList[str]:
    taken = context.snapshot
    if taken is None:
        return FrozenList()
    return FrozenList(
        relpath(entry.path, folder_of(taken))
        for entry in caller_entries(context, side=side)
    )


def loaded(
    declared: Manifest, *, paths: Sequence[str]
) -> FrozenList[tuple[str, str]]:
    found = entry_points(declared)
    return FrozenList(
        (posix(path), attribute)
        for path in paths
        for module, attribute in found
        if source(posix(path)).module == module
    )


def unused_inputs(side: Side) -> Callable[[Context], str | None]:
    def inputs(context: Context) -> str | None:
        try:
            found = caller_entries(context, side=side)
        except InvalidInputError:
            return None
        manifests = FrozenList(
            entry
            for entry in (context.snapshot.worktree if context.snapshot else ())
            if basename(entry.path) == PYPROJECT
        )
        return digest((
            python_inputs(context),
            fingerprint(indexed(found)),
            fingerprint(indexed(manifests)),
        ))

    return inputs


def vultured(side: Side, *, paths: Sequence[str], context: Context) -> Outcome:
    cwd = context.project
    excepted = exceptions_at(cwd)
    paired = pairs_tests(side, entries=excepted.entries, paths=paths)
    reach = unused.Reach(
        callers=callers(context, side=side),
        tests=callers(context, side="tests") if paired else None,
        loaded=loaded(pyproject_at(cwd), paths=paths),
    )
    found = texts(cwd, paths=(*paths, *reach.callers, *(reach.tests or ())))
    return unused.swept(
        side, paths=paths, reach=reach, sources=found, excepted=excepted
    )


def swept(
    context: Context,
    *,
    check: str,
    side: Side,
    files: Sequence[str],
    **_: Unpack[Selected],
) -> Verdict:
    try:
        outcome = vultured(side, paths=files, context=context)
    except InvalidInputError as error:
        return undecoded(context, check=check, error=error)
    return told(context, check=check, outcome=outcome)


def unused_unit(check: str, *, side: Side, files: Sequence[str]) -> Unit:
    return Unit(
        check=check,
        scope="project",
        run=partial(swept, check=check, side=side, files=files),
        tools=FrozenList(("VULTURE",)),
        side=side,
        inputs=unused_inputs(side),
    )


def unused_units(found: Sides) -> FrozenList[Unit]:
    return FrozenList((
        *(
            (unused_unit("unused", side="sources", files=found.files),)
            if found.sources
            else ()
        ),
        *(
            (unused_unit("unused-tests", side="tests", files=found.files),)
            if found.tests
            else ()
        ),
    ))


def imports(context: Context) -> FrozenList[Unit]:
    if (
        not holds(context, name=PYPROJECT, text=b"tool.importlinter")
        and not Path(context.project, CONTRACTS).is_file()
    ):
        return FrozenList()
    argv = import_linter(context.pins, locked=locked(context))
    return FrozenList((
        Unit(
            check="imports",
            scope="project",
            run=Command(argv=argv),
            tools=FrozenList(("IMPORT_LINTER",)),
        ),
    ))


def tools(_standards: str, **_: Unpack[Project]) -> FrozenList[Tool]:
    return FrozenList((SCC,))


def toolchain(context: Context) -> str:
    return " ".join(
        f"{pin}={required(context.pins, key=pin)}" for pin in ("UV", "PYTHON")
    )


def units(context: Context) -> FrozenList[Unit]:
    found = sides_of(context)
    return FrozenList((
        *repository_units(
            context,
            policy=partial(policed, standard=STANDARD_POLICY, kinds=KINDS),
            scan=partial(scanned, files=found.files),
            rules=(*required(LANGUAGES, key="python").files, PYPROJECT),
            reads=READS,
        ),
        Unit(
            check="format",
            scope="project",
            run=formatted,
            tools=FrozenList(("RUFF",)),
            config=PROFILE,
        ),
        Unit(
            check="lint",
            scope="project",
            run=partial(linted, sources=found.files),
            tools=FrozenList(("RUFF",)),
            config=PROFILE,
        ),
        types(context, files=found.files),
        *tests(context),
        *(
            rule_unit(check, row=row, found=found)
            for check, row in RULES.items()
        ),
        *unused_units(found),
        *imports(context),
        *mutation(context, sources=found.sources),
        duplication(context, formats="python"),
        volume("py,pyw"),
    ))


LANGUAGE: Final = Package(
    language="python",
    tools=tools,
    units=units,
    toolchain=toolchain,
    generated=workspace_lock,
    config=FrozenList((f"{PACKAGE}/{CONFIG}/**",)),
)
