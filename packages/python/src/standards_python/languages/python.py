from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import replace
from functools import partial
from glob import escape
from hashlib import sha256
from importlib.resources import files
from pathlib import Path
from posixpath import basename, relpath
from sys import stdlib_module_names
from typing import Final, Unpack, final

from checks.base import ast_grep
from checks.base.git_index import project_entries
from checks.base.imports import Module, source
from checks.base.schema import JsonValue, Malformed
from checks.base.sides import files_of, language_of, side_of
from checks.base.values import (
    Failed,
    Finding,
    Outcome,
    Passed,
    Reason,
    Skipped,
    Verdict,
    posix,
)
from checks.languages import shared
from checks.languages.judging import (
    exceptions_at,
    read,
    ruled,
    texts,
    told,
    undecoded,
)
from checks.languages.shared import (
    NO_UVX,
    SCC,
    ConfigReads,
    Scan,
    Standard,
    ast_grep_report,
    duplication,
    into,
    policed,
    repository_checks,
    rules_fixed,
    volume,
)
from checks.plan.declaration import Check, Command, Rule
from checks.plan.digests import digest, fingerprint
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
from standards_runtime.results import Err, Ok, Result, collected
lazy from checks.base.git_index import Entry, Snapshot
lazy from checks.base.schema import Records, Wanted
lazy from checks.base.sides import Side
lazy from checks.plan.declaration import Context, Selected
lazy from checks.plan.tools import Tool
lazy from checks.runtime.package import Project
lazy from checks.runtime.schemas import Kinds

from standards_python.languages import unused
from standards_python.languages.lexing import reworded_keys
from standards_python.languages.sourced import (
    PYPROJECT,
    SourceJudge,
    checked,
    declared_exceptions,
    pyproject_at,
    pyproject_loaded,
    sourced,
)
from standards_python.languages.workspace import (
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
    structure,
    vendor_calls,
)
from standards_python.rules.catalog import GUARDED_VENDOR_CALLS
from standards_python.rules.commands import (
    conftests,
    import_linter,
    release_arguments,
)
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
    RULE_FOLDERS,
    RULES_CONFIG,
    RULES_CORE_CONFIG,
    python_drift,
    python_wanted,
)
from standards_python.rules.items import sources_items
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
from standards_python.rules.pyproject import Pyproject
from standards_python.rules.reach import Located, located, reached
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
    exceptions=FrozenList((
        *PROFILE,
        *(f"{PACKAGE}/{folder}/**" for folder in RULE_FOLDERS),
    )),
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
NO_LOCK: Final = Verdict(status=Skipped(reason=Reason(text="no uv.lock")))
NO_UV: Final = Verdict(
    status=Skipped(reason=Reason(text="uv not installed", fix="install uv"))
)
NO_FORK: Final = Verdict(
    status=Skipped(
        reason=Reason(
            text="mutmut needs os.fork", fix="run it on Linux, macOS or WSL"
        )
    )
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
    return FrozenList(("uvx", "-q", f"ruff@{context.pins.RUFF}"))


def config_line(
    context: Context, *, shell: Sequence[str] = (), excepted: bool = True
) -> Result[str, Malformed]:
    declared = declared_exceptions(context.project)
    if isinstance(declared, Err):
        return declared
    entries = declared.value.entries if excepted else ()
    return Ok(
        value=ruff_config(entries, shell=shell, skipped=declared.value.skipped)
    )


def ruff_base(context: Context) -> FrozenList[str]:
    if configured(context, section="[tool.ruff"):
        return FrozenList()
    return FrozenList(("--config", STANDARD))


def ruff(
    context: Context, *, command: str, config: str, flags: Sequence[str]
) -> FrozenList[str]:
    return FrozenList((
        *ruff_of(context),
        command,
        *ruff_base(context),
        "--config",
        config,
        *flags,
        ".",
    ))


def executed(context: Context, *, check: str, argv: Sequence[str]) -> int:
    return appended(context, argv=argv, log=log_of(context, name=check))


def formatted(
    context: Context, *, flags: Sequence[str], **_: Unpack[Selected]
) -> Verdict:
    excepted = config_line(context)
    if isinstance(excepted, Err):
        return undecoded(context, check="format", error=excepted.error)
    status = executed(
        context,
        check="format",
        argv=ruff(
            context, command="format", config=excepted.value, flags=flags
        ),
    )
    return exited(status, missing=NO_UVX)


def logged_text(context: Context, *, name: str) -> str:
    return Path(context.logs, name).read_bytes().decode()


def stale_ruff(
    context: Context, *, defaults: str, sources: Sequence[str]
) -> Outcome | Verdict:
    files = into(
        context,
        check="lint",
        name="ruff-files",
        argv=ruff(
            context, command="check", config=defaults, flags=("--show-files",)
        ),
    )
    if files:
        return FAILED
    status = into(
        context,
        check="lint",
        name="ruff-findings.json",
        argv=ruff(
            context,
            command="check",
            config=defaults,
            flags=("--output-format=json",),
        ),
    )
    if status > 1:
        return FAILED
    ran = RuffRun(
        files=logged_text(context, name="ruff-files"),
        report=decode_json(
            logged_text(context, name="ruff-findings.json"),
            schema=list[RuffFinding],
        ),
        cwd=context.project,
    )
    stale = ruff_stale(
        ran, tracked=sources, exceptions=exceptions_at(context.project)
    )
    if isinstance(stale, Err):
        return undecoded(context, check="lint", error=stale.error)
    return stale.value


@final
@record
class LintConfigs:
    excepted: str
    defaults: str


def lint_configs(
    context: Context, *, sources: Sequence[str]
) -> Result[LintConfigs, Malformed]:
    loaded = pyproject_loaded(context.project)
    if isinstance(loaded, Err):
        return loaded
    shell = purity.shell_paths(loaded.value, paths=sources)
    excepted = config_line(context, shell=shell)
    if isinstance(excepted, Err):
        return excepted
    defaults = config_line(context, shell=shell, excepted=False)
    if isinstance(defaults, Err):
        return defaults
    return Ok(
        value=LintConfigs(excepted=excepted.value, defaults=defaults.value)
    )


def ruff_stale_of(
    context: Context, *, configs: LintConfigs, sources: Sequence[str]
) -> Outcome | Verdict:
    if configs.defaults == configs.excepted:
        return Outcome()
    return stale_ruff(context, defaults=configs.defaults, sources=sources)


def lint_judged(
    context: Context,
    *,
    configs: LintConfigs,
    sources: Sequence[str],
    status: int,
) -> Outcome | Verdict:
    found = ruff_findings(
        decode_json(
            logged_text(context, name="ruff.json"), schema=list[RuffFinding]
        ),
        root=context.project,
    )
    if isinstance(found, Err):
        return undecoded(context, check="lint", error=found.error)
    stale = ruff_stale_of(context, configs=configs, sources=sources)
    if isinstance(stale, Verdict):
        return stale
    return lint_outcome(found.value, status=status, stale=stale)


def relinted(
    context: Context, *, sources: Sequence[str], **_: Unpack[Selected]
) -> Verdict:
    configs = lint_configs(context, sources=sources)
    if isinstance(configs, Err):
        return undecoded(context, check="lint", error=configs.error)
    status = executed(
        context,
        check="lint",
        argv=ruff(
            context,
            command="check",
            config=configs.value.excepted,
            flags=("--fix",),
        ),
    )
    return exited(status, missing=NO_UVX)


def linted(
    context: Context, *, sources: Sequence[str], **_: Unpack[Selected]
) -> Verdict:
    configs = lint_configs(context, sources=sources)
    if isinstance(configs, Err):
        return undecoded(context, check="lint", error=configs.error)
    excepted = configs.value.excepted
    status = into(
        context,
        check="lint",
        name="ruff.json",
        argv=ruff(
            context,
            command="check",
            config=excepted,
            flags=("--output-format=json",),
        ),
    )
    stop = stopped(status, missing=NO_UVX, failure=FAILED, tolerated=1)
    if stop is not None:
        return stop
    judged = lint_judged(
        context, configs=configs.value, sources=sources, status=status
    )
    if isinstance(judged, Verdict):
        return judged
    return told(context, check="lint", outcome=judged)


def types_config(context: Context) -> str | None:
    if configured(context, section="[tool.basedpyright]"):
        return PYPROJECT
    root = Path(context.project).as_posix()
    path = STANDARD
    config = basedpyright_config(
        path,
        pyproject=decode_toml(Path(path).read_text("utf-8"), schema=Pyproject),
        extra_paths=(f"{root}/src", root),
    )
    if isinstance(config, Err):
        _ = Path(log_of(context, name="types")).write_text(
            f"types: {config.error.message}\n", encoding="utf-8"
        )
        return None
    _ = Path(context.logs, "pyrightconfig.json").write_text(
        f"{config.value}\n", encoding="utf-8"
    )
    return Path(context.logs).as_posix()


def type_report(context: Context) -> Result[FrozenList[Finding], Malformed]:
    report = decode_json(
        logged_text(context, name="basedpyright.json"),
        schema=Mapping[str, JsonValue],
    )
    diagnostics = diagnostics_of(report)
    if isinstance(diagnostics, Err):
        return diagnostics
    return type_findings(
        validate(diagnostics.value, schema=list[Diagnostic]),
        root=context.project,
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
            f"basedpyright@{context.pins.BASEDPYRIGHT}",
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
    found = type_report(context)
    if isinstance(found, Err):
        return undecoded(context, check="types", error=found.error)
    return told(
        context, check="types", outcome=reported(found.value, status=status)
    )


def types(context: Context, *, files: Sequence[str]) -> Check:
    return Check(
        name="types",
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
    if not report.is_file():
        return Verdict(status=Failed())
    decoded = decode_xml(report.read_bytes().decode(errors="replace"))
    if isinstance(decoded, Err):
        return undecoded(context, check=check, error=decoded.error)
    return Verdict(
        status=Failed(),
        findings=failures(context.project, report=decoded.value),
    )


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
    return Verdict(status=Passed() if status == 0 else Failed())


def tests(context: Context) -> FrozenList[Check]:
    if not locked(context):
        return FrozenList((Check(name="test", scope="project", run=NO_LOCK),))
    return FrozenList((Check(name="test", scope="project", run=measured),))


def survived(
    context: Context, *, modules: Sequence[str], log: Path
) -> Result[MutmutJudgement, Malformed]:
    diffs = collected(
        FrozenList(
            decode_json(text, schema=Mapping[str, str])
            for text in texts(
                context.project, paths=map(mutant_diffs, modules)
            ).values()
        )
    )
    if isinstance(diffs, Err):
        return diffs
    ran = MutmutRun(
        log=read(context.project, path=log.as_posix()) or "",
        metadata=FrozenOrderedDict(
            (path, decode_json(text, schema=MutmutMetadata))
            for path, text in texts(
                context.project, paths=map(mutant_metadata, modules)
            ).items()
        ),
        reworded=FrozenOrderedSet(
            key for diff in diffs.value for key in reworded_keys(diff)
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


def shell_only(
    context: Context, *, sources: Sequence[str]
) -> Result[FrozenList[str], Malformed]:
    loaded = pyproject_loaded(context.project)
    if isinstance(loaded, Err):
        return loaded
    cores = purity.core_modules(loaded.value)
    return Ok(
        value=FrozenList(
            path for path in sources if purity.in_shell(path, cores=cores)
        )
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
    found = shell_only(context, sources=sources)
    if isinstance(found, Err):
        return undecoded(context, check="mutation", error=found.error)
    shell = found.value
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
        return Verdict(status=Passed())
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
    judged = survived(context, modules=mutable, log=run_log)
    if isinstance(judged, Err):
        return undecoded(context, check="mutation", error=judged.error)
    return mutation_verdict(context, judged=judged.value, modules=selected)


def own_modules(context: Context, *, paths: Sequence[str]) -> Iterator[Module]:
    for path, text in texts(context.project, paths=paths).items():
        yield Module(path=path, origin=source(path), text=text)


def dependency_modules(
    context: Context, *, taken: Snapshot
) -> Result[FrozenList[Module], Malformed]:
    folders = dependency_folders(context, taken=taken)
    if isinstance(folders, Err):
        return folders
    return Ok(
        value=located(
            taken.root,
            found=FrozenList(
                Located(
                    folder=folder,
                    path=entry.path,
                    text=read(taken.root, path=entry.path),
                )
                for folder in folders.value
                for entry in python_entries(
                    taken, folder=folder, side="sources"
                )
            ),
        )
    )


def reach_inputs(
    context: Context,
) -> FrozenOrderedDict[str, FrozenList[str]] | None:
    snapshot = context.snapshot
    if isinstance(snapshot, Err):
        return None
    taken = snapshot.value
    found = sides_of(context)
    owned = FrozenList(own_modules(context, paths=found.files))
    others = dependency_modules(context, taken=taken)
    if isinstance(others, Err):
        return None
    return reached(
        FrozenList((*owned, *others.value)),
        sources=found.sources,
        tests=found.tests,
    )


def mutation(context: Context, *, sources: Sequence[str]) -> FrozenList[Check]:
    if not sources:
        return FrozenList()
    return FrozenList((
        Check(
            name="mutation",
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


def guarded_calls(
    context: Context, *, files: Sequence[str]
) -> Result[Outcome, Malformed]:
    root = context.project
    declared = pyproject_loaded(root)
    if isinstance(declared, Err):
        return declared
    exceptions = declared_exceptions(root)
    if isinstance(exceptions, Err):
        return exceptions
    return Ok(
        value=vendor_calls.run(
            declared.value,
            sources=texts(root, paths=files),
            exceptions=exceptions.value,
            standard=STANDARD_MODULES,
        )
    )


RULES: Final[FrozenOrderedDict[str, Rule[SourceJudge]]] = FrozenOrderedDict({
    "immutability": Rule(judge=partial(sourced, judge=immutability.run)),
    "purity": Rule(judge=pure, inputs=purity_inputs),
    "structure": Rule(judge=partial(sourced, judge=structure.run)),
    GUARDED_VENDOR_CALLS: Rule(judge=guarded_calls),
})


def rule_check(check: str, *, row: Rule[SourceJudge], found: Sides) -> Check:
    return Check(
        name=check,
        scope=row.scope,
        run=partial(checked, check=check, judge=row.judge, files=found.files),
        inputs=row.inputs,
    )


def rule_scans(
    files: Sequence[str], *, declared: Pyproject
) -> FrozenList[Scan]:
    return FrozenList((
        Scan(
            config=Path(HOME, RULES_CONFIG).as_posix(),
            files=FrozenList(files),
            names_items=False,
        ),
        Scan(
            config=Path(HOME, RULES_CORE_CONFIG).as_posix(),
            files=purity.core_paths(declared, paths=files),
            names_items=False,
        ),
    ))


def scanned(
    context: Context, *, files: Sequence[str], **_: Unpack[Selected]
) -> Verdict:
    loaded = pyproject_loaded(context.project)
    if isinstance(loaded, Err):
        return undecoded(context, check="rules", error=loaded.error)
    scans = rule_scans(files, declared=loaded.value)
    report = ast_grep_report(context, scans=scans)
    if isinstance(report, Verdict):
        return report
    return ruled(
        context,
        check="rules",
        judge=partial(banned_judged, context, report=report, files=files),
    )


def rules_rewritten(
    context: Context, *, files: Sequence[str], **_: Unpack[Selected]
) -> Verdict:
    loaded = pyproject_loaded(context.project)
    if isinstance(loaded, Err):
        return undecoded(context, check="rules", error=loaded.error)
    declared = declared_exceptions(context.project)
    if isinstance(declared, Err):
        return undecoded(context, check="rules", error=declared.error)
    return rules_fixed(
        context,
        scans=rule_scans(files, declared=loaded.value),
        exceptions=declared.value,
    )


def rewriting(check: Check, *, files: Sequence[str]) -> Check:
    if check.name != "rules":
        return check
    return replace(check, fix=partial(rules_rewritten, files=files))


def banned_judged(
    context: Context, *, report: str, files: Sequence[str]
) -> Result[Outcome, Malformed]:
    declared = declared_exceptions(context.project)
    if isinstance(declared, Err):
        return declared
    sources = texts(context.project, paths=files)
    named = ast_grep.named_files(files, exceptions=declared.value)
    matched = ast_grep.located(
        report,
        items=sources_items(
            FrozenOrderedDict(
                (path, text) for path, text in sources.items() if path in named
            )
        ),
        records=known(ast_grep.wanted(report)),
    )
    if isinstance(matched, Err):
        return matched
    return Ok(
        value=banned.run(
            matched.value,
            sources=sources,
            exceptions=declared.value,
            standard=STANDARD_MODULES,
        )
    )


def dependency_folders(
    context: Context, *, taken: Snapshot
) -> Result[FrozenList[str], Malformed]:
    root = Path(taken.root).resolve()
    found = dependencies(context)
    if isinstance(found, Err):
        return found
    return Ok(
        value=FrozenList(
            resolved.relative_to(root).as_posix() or "."
            for dependency in found.value
            if (resolved := dependency.resolve()).is_relative_to(root)
        )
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


def caller_entries(
    context: Context, *, side: Side
) -> Result[FrozenList[Entry], Malformed]:
    snapshot = context.snapshot
    if isinstance(snapshot, Err):
        return Ok(value=FrozenList())
    taken = snapshot.value
    folder = folder_of(taken)
    declared = pyproject_loaded(context.project)
    if isinstance(declared, Err):
        return declared
    folders = dependency_folders(context, taken=taken)
    if isinstance(folders, Err):
        return folders
    name = declared.value.project.name
    return Ok(
        value=FrozenList((
            *own_callers(taken, side=side),
            *(
                entry
                for found in folders.value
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
    )


def callers(
    context: Context, *, side: Side
) -> Result[FrozenList[str], Malformed]:
    snapshot = context.snapshot
    if isinstance(snapshot, Err):
        return Ok(value=FrozenList())
    taken = snapshot.value
    found = caller_entries(context, side=side)
    if isinstance(found, Err):
        return found
    return Ok(
        value=FrozenList(
            relpath(entry.path, folder_of(taken)) for entry in found.value
        )
    )


def loaded(
    declared: Pyproject, *, paths: Sequence[str]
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
        found = caller_entries(context, side=side)
        if isinstance(found, Err):
            return None
        manifests = FrozenList(
            entry
            for entry in (
                context.snapshot.value.worktree
                if isinstance(context.snapshot, Ok)
                else ()
            )
            if basename(entry.path) == PYPROJECT
        )
        return digest((
            python_inputs(context),
            fingerprint(shared.files(found.value)),
            fingerprint(shared.files(manifests)),
        ))

    return inputs


def tested_callers(
    context: Context, *, paired: bool
) -> Result[FrozenList[str] | None, Malformed]:
    if not paired:
        return Ok(value=None)
    found = callers(context, side="tests")
    if isinstance(found, Err):
        return found
    return Ok(value=found.value)


def vultured(
    side: Side, *, paths: Sequence[str], context: Context
) -> Result[Outcome, Malformed]:
    cwd = context.project
    excepted = exceptions_at(cwd)
    paired = pairs_tests(side, entries=excepted.entries, paths=paths)
    found = callers(context, side=side)
    if isinstance(found, Err):
        return found
    tested = tested_callers(context, paired=paired)
    if isinstance(tested, Err):
        return tested
    declared = pyproject_loaded(cwd)
    if isinstance(declared, Err):
        return declared
    reach = unused.Reach(
        callers=found.value,
        tests=tested.value,
        loaded=loaded(declared.value, paths=paths),
    )
    sources = texts(cwd, paths=(*paths, *reach.callers, *(reach.tests or ())))
    return Ok(
        value=unused.swept(
            side, paths=paths, reach=reach, sources=sources, excepted=excepted
        )
    )


def swept(
    context: Context,
    *,
    check: str,
    side: Side,
    files: Sequence[str],
    **_: Unpack[Selected],
) -> Verdict:
    return ruled(
        context,
        check=check,
        judge=partial(vultured, side, paths=files, context=context),
    )


def unused_check(check: str, *, side: Side, files: Sequence[str]) -> Check:
    return Check(
        name=check,
        scope="project",
        run=partial(swept, check=check, side=side, files=files),
        tools=FrozenList(("VULTURE",)),
        side=side,
        inputs=unused_inputs(side),
    )


def unused_checks(found: Sides) -> FrozenList[Check]:
    return FrozenList((
        *(
            (unused_check("unused", side="sources", files=found.files),)
            if found.sources
            else ()
        ),
        *(
            (unused_check("unused-tests", side="tests", files=found.files),)
            if found.tests
            else ()
        ),
    ))


def imports(context: Context) -> FrozenList[Check]:
    if (
        not holds(context, name=PYPROJECT, text=b"tool.importlinter")
        and not Path(context.project, CONTRACTS).is_file()
    ):
        return FrozenList()
    argv = import_linter(context.pins, locked=locked(context))
    return FrozenList((
        Check(
            name="imports",
            scope="project",
            run=Command(argv=argv),
            tools=FrozenList(("IMPORT_LINTER",)),
        ),
    ))


def tools(
    _standards: str, **_: Unpack[Project]
) -> Result[FrozenList[Tool], Malformed]:
    return Ok(value=FrozenList((SCC,)))


def toolchain(context: Context) -> str:
    return " ".join((f"UV={context.pins.UV}", f"PYTHON={context.pins.PYTHON}"))


def checks(context: Context) -> FrozenList[Check]:
    found = sides_of(context)
    return FrozenList((
        *(
            rewriting(check, files=found.files)
            for check in repository_checks(
                context,
                policy=partial(policed, standard=STANDARD_POLICY, kinds=KINDS),
                scan=partial(scanned, files=found.files),
                rules=(*files_of("python").files, PYPROJECT),
                reads=READS,
            )
        ),
        Check(
            name="format",
            scope="project",
            run=partial(formatted, flags=("--check",)),
            tools=FrozenList(("RUFF",)),
            config=PROFILE,
            fix=partial(formatted, flags=()),
        ),
        Check(
            name="lint",
            scope="project",
            run=partial(linted, sources=found.files),
            tools=FrozenList(("RUFF",)),
            config=PROFILE,
            fix=partial(relinted, sources=found.files),
        ),
        types(context, files=found.files),
        *tests(context),
        *(
            rule_check(check, row=row, found=found)
            for check, row in RULES.items()
        ),
        *unused_checks(found),
        *imports(context),
        *mutation(context, sources=found.sources),
        duplication(context, formats="python"),
        volume("py,pyw"),
    ))


LANGUAGE: Final = Package(
    language="python",
    tools=tools,
    checks=checks,
    toolchain=toolchain,
    generated=workspace_lock,
    config=FrozenList((f"{PACKAGE}/{CONFIG}/**",)),
)
