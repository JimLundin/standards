from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import partial
from glob import escape
from hashlib import sha256
from importlib.resources import files
from pathlib import Path
from posixpath import basename, relpath
from sys import stdlib_module_names
from typing import Final, final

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
    item_report,
    policed,
    repository_units,
    stopping,
    volume,
)
from checks.gates.shared import files as indexed
from checks.plan.declaration import Command, Rule, Unit
from checks.plan.units import digest, fingerprint
from checks.plan.verdicts import (
    FAILED,
    StoppedError,
    ensured,
    exited,
    present,
    started,
    succeeded,
)
from checks.runtime import schemas
from checks.runtime.decoder import decode_json, decode_toml, validate
from checks.runtime.markup import decode_xml
from checks.runtime.package import Package, Readers
from checks.runtime.process import appended, invoked, removed
from checks.runtime.runner import log_of
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet
lazy from checks.base.git_index import Entry, Snapshot
lazy from checks.base.schema import Records, Wanted
lazy from checks.base.sides import Side
lazy from checks.plan.declaration import Context
lazy from checks.plan.tools import Tool
lazy from checks.runtime.schemas import Kinds

from standards_python.gates import unused
from standards_python.gates.lexing import reworded_keys
from standards_python.gates.sourced import (
    PYPROJECT,
    Manifest,
    SourceJudge,
    checked,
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
)
from standards_python.rules import structure as structure_rule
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
    schemas.declared(pyproject.PYPROJECT, Pyproject),
))
HOME: Final = Path(str(files("standards_python"))).as_posix()
PACKAGE: Final = "packages/python/src/standards_python"
PROFILE: Final = FrozenList((f"{PACKAGE}/{PYTHON_STANDARD}",))
READS: Final = ConfigReads(
    FrozenList((*PROFILE, f"{PACKAGE}/{RULES_FOLDER}/**")),
    FrozenList((
        f"{PACKAGE}/{CONFIG}/rules/**",
        f"{PACKAGE}/{CONFIG}/rules-core/**",
    )),
)
STANDARD_POLICY: Final = Standard(
    replace(PYTHON, home=HOME),
    python_drift,
    python_wanted,
    Readers(policy.parse, policy.findings, policy.suppressions),
)


def known(wanted: Sequence[Wanted]) -> Records:
    return schemas.known(KINDS, wanted)


def staged(want: Callable[[Records], Sequence[Wanted]]) -> Records:
    return schemas.staged(KINDS, want)


LOCK: Final = "uv.lock"
CONTRACTS: Final = ".importlinter"
NO_LOCK: Final = Verdict("skipped", "no uv.lock")
NO_UV: Final = Verdict("skipped", "uv not installed", "install uv")
NO_FORK: Final = Verdict(
    "skipped", "mutmut needs os.fork", "run it on Linux, macOS or WSL"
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
@dataclass(frozen=True, slots=True)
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
        FrozenList(path for _, path in found),
        FrozenList(path for side, path in found if side == "sources"),
        FrozenList(path for side, path in found if side == "tests"),
    )


def holds(context: Context, name: str, text: bytes) -> bool:
    found = Path(context.project, name)
    return found.is_file() and text in found.read_bytes()


def configured(context: Context, section: str) -> bool:
    found = Path(context.project, PYPROJECT)
    return found.is_file() and any(
        line.startswith(section)
        for line in found.read_bytes().decode(errors="replace").splitlines()
    )


def workspace(context: Context) -> str:
    found = invoked(context, ("uv", "workspace", "dir"))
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
    return FrozenList(("uvx", "-q", f"ruff@{required(context.pins, 'RUFF')}"))


def config_line(
    context: Context, shell: Sequence[str] = (), *, excepted: bool = True
) -> str:
    entries = exceptions_at(context.project).entries if excepted else ()
    return ruff_config(entries, shell)


def ruff_base(context: Context) -> FrozenList[str]:
    if configured(context, "[tool.ruff"):
        return FrozenList()
    return FrozenList(("--config", STANDARD))


def ruff(
    context: Context, command: str, config: str, *flags: str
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


def executed(context: Context, check: str, argv: Sequence[str]) -> int:
    return appended(context, argv, log_of(context, check))


@stopping
def formatted(
    flags: Sequence[str], context: Context, _: Sequence[str]
) -> Verdict:
    try:
        excepted = config_line(context)
    except InvalidInputError as error:
        return undecoded(context, "format", error)
    status = executed(
        context, "format", ruff(context, "format", excepted, *flags)
    )
    return exited(status, NO_UVX)


def logged_text(context: Context, name: str) -> str:
    return Path(context.logs, name).read_bytes().decode()


def stale_ruff(
    context: Context, defaults: str, sources: Sequence[str]
) -> Outcome:
    files = into(
        context,
        "lint",
        "ruff-files",
        ruff(context, "check", defaults, "--show-files"),
    )
    succeeded(files, FAILED)
    status = into(
        context,
        "lint",
        "ruff-findings.json",
        ruff(context, "check", defaults, "--output-format=json"),
    )
    ensured(FAILED, condition=status <= 1)
    ran = RuffRun(
        logged_text(context, "ruff-files"),
        decode_json(
            logged_text(context, "ruff-findings.json"), list[StaleFinding]
        ),
        context.project,
    )
    return ruff_stale(ran, sources, exceptions_at(context.project))


def lint_config(
    sources: Sequence[str], context: Context, *, excepted: bool = True
) -> str:
    shell = purity.shell_paths(pyproject_at(context.project), sources)
    return config_line(context, shell, excepted=excepted)


@stopping
def relinted(
    sources: Sequence[str], context: Context, _: Sequence[str]
) -> Verdict:
    try:
        excepted = lint_config(sources, context)
    except InvalidInputError as error:
        return undecoded(context, "lint", error)
    status = executed(
        context, "lint", ruff(context, "check", excepted, "--fix")
    )
    return exited(status, NO_UVX)


@stopping
def linted(
    sources: Sequence[str], context: Context, _: Sequence[str]
) -> Verdict:
    try:
        excepted = lint_config(sources, context)
        defaults = lint_config(sources, context, excepted=False)
    except InvalidInputError as error:
        return undecoded(context, "lint", error)
    status = into(
        context,
        "lint",
        "ruff.json",
        ruff(context, "check", excepted, "--output-format=json"),
    )
    ensured(FAILED, condition=started(status, NO_UVX) <= 1)
    try:
        found = ruff_findings(
            decode_json(logged_text(context, "ruff.json"), list[RuffFinding]),
            context.project,
        )
        stale = (
            stale_ruff(context, defaults, sources)
            if defaults != excepted
            else Outcome()
        )
    except InvalidInputError as error:
        return undecoded(context, "lint", error)
    return told(context, "lint", lint_outcome(found, status, stale))


def types_config(context: Context) -> str | None:
    if configured(context, "[tool.basedpyright]"):
        return PYPROJECT
    root = Path(context.project).as_posix()
    path = STANDARD
    try:
        config = basedpyright_config(
            path,
            decode_toml(Path(path).read_text("utf-8"), Pyproject),
            (f"{root}/src", root),
        )
    except (InvalidInputError, KeyError) as error:
        _ = Path(log_of(context, "types")).write_text(
            f"types: {error}\n", encoding="utf-8"
        )
        return None
    _ = Path(context.logs, "pyrightconfig.json").write_text(
        f"{config}\n", encoding="utf-8"
    )
    return Path(context.logs).as_posix()


@stopping
def typed(files: Sequence[str], context: Context, _: Sequence[str]) -> Verdict:
    config = present(types_config(context), FAILED)
    probe = into(
        context,
        "types",
        "environment",
        ("uv", "run", "--frozen", "-q", "python", "-c", ENVIRONMENT),
    )
    succeeded(started(probe, NO_UV), FAILED)
    status = started(
        into(
            context,
            "types",
            "basedpyright.json",
            (
                "uvx",
                "-q",
                f"basedpyright@{required(context.pins, 'BASEDPYRIGHT')}",
                "--project",
                config,
                "--pythonpath",
                logged_text(context, "environment").strip(),
                "--outputjson",
                *files,
            ),
        ),
        NO_UVX,
    )
    try:
        report = decode_json(
            logged_text(context, "basedpyright.json"), Mapping[str, JsonValue]
        )
        found = type_findings(
            validate(diagnostics_of(report), list[Diagnostic]), context.project
        )
    except InvalidInputError as error:
        return undecoded(context, "types", error)
    return told(context, "types", reported(found, status))


def types(context: Context, files: Sequence[str]) -> Unit:
    return Unit(
        "types",
        "project",
        partial(typed, files) if locked(context) else NO_LOCK,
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


def failed_tests(context: Context, check: str, report: Path) -> Verdict:
    try:
        found = (
            failures(
                context.project,
                decode_xml(report.read_bytes().decode(errors="replace")),
            )
            if report.is_file()
            else FrozenList[Finding]()
        )
    except InvalidInputError as error:
        return undecoded(context, check, error)
    return Verdict("failed", findings=found)


def pytested(
    context: Context,
    check: str,
    runner: Sequence[str],
    arguments: Sequence[str],
) -> None:
    report = Path(context.logs, f"{check}.xml")
    report.unlink(missing_ok=True)
    status = executed(
        context,
        check,
        (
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
    if started(status, NO_UV):
        raise StoppedError(failed_tests(context, check, report))


@stopping
def measured(context: Context, _: Sequence[str]) -> Verdict:
    pytested(context, "test", ("coverage", "run", "-m"), thorough(context))
    status = executed(
        context, "test", (*UV_RUN, "python", "-m", "coverage", "report")
    )
    return Verdict("passed" if status == 0 else "failed")


def tests(context: Context) -> FrozenList[Unit]:
    if not locked(context):
        return FrozenList((Unit("test", "project", NO_LOCK),))
    return FrozenList((Unit("test", "project", measured),))


def survived(
    context: Context, modules: Sequence[str], log: Path
) -> MutmutJudgement:
    ran = MutmutRun(
        read(context.project, log.as_posix()) or "",
        FrozenOrderedDict(
            (path, decode_json(text, MutmutMetadata))
            for path, text in texts(
                context.project, map(mutant_metadata, modules)
            ).items()
        ),
        FrozenOrderedSet(
            key
            for text in texts(
                context.project, map(mutant_diffs, modules)
            ).values()
            for key in reworded_keys(
                valid(decode_json(text, Mapping[str, str]))
            )
        ),
    )
    return judge_mutmut(ran, modules, exceptions_at(context.project))


def mutation_verdict(
    context: Context, judged: MutmutJudgement, modules: Sequence[str]
) -> Verdict:
    return replace(
        told(context, "mutation", mutmut_outcome(judged)),
        passed=passing_modules(judged, modules),
        owned=module_findings(judged, modules),
    )


def shell_only(context: Context, sources: Sequence[str]) -> FrozenList[str]:
    cores = purity.core_modules(pyproject_at(context.project))
    return FrozenList(path for path in sources if purity.in_shell(path, cores))


def mutmut_run(
    shell: Sequence[str], modules: Sequence[str], jobs: int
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


@stopping
def mutated(
    sources: Sequence[str], context: Context, modules: Sequence[str]
) -> Verdict:
    try:
        shell = shell_only(context, sources)
    except InvalidInputError as error:
        return undecoded(context, "mutation", error)
    probe = executed(context, "mutation", (*UV_RUN, "python", "-c", FORK))
    succeeded(started(probe, NO_UV), NO_FORK)
    removed(Path(context.project, "mutants").as_posix())
    run_log = Path(context.logs, "mutmut-run")
    status = appended(
        context, mutmut_run(shell, modules, context.jobs), str(run_log)
    )
    told_run = run_log.read_bytes()
    with Path(log_of(context, "mutation")).open("ab") as log:
        _ = log.write(told_run)
    if NOTHING_MATCHES in told_run:
        return Verdict("passed")
    succeeded(status, FAILED)
    mutable = FrozenList(path for path in modules if path not in shell)
    diffed = executed(
        context, "mutation", (*UV_RUN, "python", "-c", MUTMUT_DIFFS, *mutable)
    )
    succeeded(diffed, FAILED)
    try:
        judged = survived(context, mutable, run_log)
    except InvalidInputError as error:
        return undecoded(context, "mutation", error)
    return mutation_verdict(context, judged, modules)


def own_modules(context: Context, paths: Sequence[str]) -> Iterator[Module]:
    for path, text in texts(context.project, paths).items():
        yield Module(path, source(path), text)


def dependency_modules(context: Context, taken: Snapshot) -> FrozenList[Module]:
    return located(
        taken.root,
        FrozenList(
            Located(folder, entry.path, read(taken.root, entry.path))
            for folder in dependency_folders(context, taken)
            for entry in python_entries(taken, folder, "sources")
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
            *own_modules(context, found.files),
            *dependency_modules(context, taken),
        ))
    except InvalidInputError:
        return None
    return reached(modules, found.sources, found.tests)


def mutation(context: Context, sources: Sequence[str]) -> FrozenList[Unit]:
    if not sources:
        return FrozenList()
    return FrozenList((
        Unit(
            "mutation",
            "modules",
            partial(mutated, sources) if locked(context) else NO_LOCK,
            packages=FrozenList(sources),
            reached=reach_inputs,
            parallel=True,
        ),
    ))


STANDARD_MODULES: Final = FrozenList(sorted(stdlib_module_names))

RULES: Final[FrozenOrderedDict[str, Rule[SourceJudge]]] = FrozenOrderedDict({
    "immutability": Rule(partial(sourced, immutability.run)),
    "purity": Rule(pure, inputs=purity_inputs),
    "structure": Rule(partial(sourced, structure_rule.run)),
})


def rule_unit(check: str, row: Rule[SourceJudge], found: Sides) -> Unit:
    return Unit(
        check,
        row.scope,
        partial(checked, check, row.judge, found.files),
        inputs=row.inputs,
    )


def rule_scans(files: Sequence[str], context: Context) -> FrozenList[Scan]:
    return FrozenList((
        Scan(
            Path(HOME, RULES_CONFIG).as_posix(),
            FrozenList(files),
            names_items=True,
        ),
        Scan(
            Path(HOME, RULES_CORE_CONFIG).as_posix(),
            purity.core_paths(pyproject_at(context.project), files),
            names_items=False,
        ),
    ))


@stopping
def scanned(
    files: Sequence[str], context: Context, _: Sequence[str]
) -> Verdict:
    scans = rule_scans(files, context)
    report = ast_grep_report(context, scans)
    items = item_report(context, scans)
    return ruled(
        context,
        "rules",
        lambda: banned.run(
            ast_grep.named(
                report, items, known(ast_grep.wanted(report, items))
            ),
            texts(context.project, files),
            exceptions_at(context.project),
            STANDARD_MODULES,
        ),
    )


def dependency_folders(context: Context, taken: Snapshot) -> FrozenList[str]:
    root = Path(taken.root).resolve()
    return FrozenList(
        found.relative_to(root).as_posix() or "."
        for dependency in dependencies(context)
        if (found := dependency.resolve()).is_relative_to(root)
    )


def dependents(
    taken: Snapshot, folder: str, name: str
) -> Iterator[tuple[str, Use]]:
    for dependent in manifest_folders(taken, folder):
        declared = pyproject_at(Path(taken.root, dependent).as_posix())
        if use := dependent_use(declared, dependent, folder, name):
            yield dependent, use


def caller_entries(context: Context, side: Side) -> FrozenList[Entry]:
    taken = context.snapshot
    if taken is None:
        return FrozenList()
    folder = folder_of(taken)
    name = load_pyproject(pyproject_at(context.project)).project.name
    return FrozenList((
        *own_callers(taken, side),
        *(
            entry
            for found in dependency_folders(context, taken)
            for entry in python_entries(taken, found, "sources")
        ),
        *(
            entry
            for found, use in dependents(taken, folder, name)
            for entry in python_entries(taken, found, called_side(use))
        ),
    ))


def callers(context: Context, side: Side) -> FrozenList[str]:
    taken = context.snapshot
    if taken is None:
        return FrozenList()
    return FrozenList(
        relpath(entry.path, folder_of(taken))
        for entry in caller_entries(context, side)
    )


def loaded(
    declared: Manifest, paths: Sequence[str]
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
            found = caller_entries(context, side)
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


def vultured(side: Side, paths: Sequence[str], context: Context) -> Outcome:
    cwd = context.project
    excepted = exceptions_at(cwd)
    paired = pairs_tests(side, excepted.entries, paths)
    reach = unused.Reach(
        callers(context, side),
        callers(context, "tests") if paired else None,
        loaded(pyproject_at(cwd), paths),
    )
    found = texts(cwd, (*paths, *reach.callers, *(reach.tests or ())))
    return unused.swept(side, paths, reach, found, excepted)


def swept(
    check: str,
    side: Side,
    files: Sequence[str],
    context: Context,
    _: Sequence[str],
) -> Verdict:
    try:
        outcome = vultured(side, files, context)
    except InvalidInputError as error:
        return undecoded(context, check, error)
    return told(context, check, outcome)


def unused_unit(check: str, side: Side, files: Sequence[str]) -> Unit:
    return Unit(
        check,
        "project",
        partial(swept, check, side, files),
        tools=FrozenList(("VULTURE",)),
        side=side,
        inputs=unused_inputs(side),
    )


def unused_units(found: Sides) -> FrozenList[Unit]:
    return FrozenList((
        *(
            (unused_unit("unused", "sources", found.files),)
            if found.sources
            else ()
        ),
        *(
            (unused_unit("unused-tests", "tests", found.files),)
            if found.tests
            else ()
        ),
    ))


def imports(context: Context) -> FrozenList[Unit]:
    if (
        not holds(context, PYPROJECT, b"tool.importlinter")
        and not Path(context.project, CONTRACTS).is_file()
    ):
        return FrozenList()
    argv = import_linter(context.pins, locked=locked(context))
    return FrozenList((
        Unit(
            "imports",
            "project",
            Command(argv),
            tools=FrozenList(("IMPORT_LINTER",)),
        ),
    ))


def tools(_standards: str, _project: str) -> FrozenList[Tool]:
    return FrozenList((SCC,))


def toolchain(context: Context) -> str:
    return " ".join(
        f"{pin}={required(context.pins, pin)}" for pin in ("UV", "PYTHON")
    )


def units(context: Context) -> FrozenList[Unit]:
    found = sides_of(context)
    return FrozenList((
        *repository_units(
            context,
            partial(policed, STANDARD_POLICY, KINDS),
            partial(scanned, found.files),
            (*required(LANGUAGES, "python").files, PYPROJECT),
            READS,
        ),
        Unit(
            "format",
            "project",
            partial(formatted, ("--check",)),
            tools=FrozenList(("RUFF",)),
            config=PROFILE,
            fix=partial(formatted, ()),
        ),
        Unit(
            "lint",
            "project",
            partial(linted, found.files),
            tools=FrozenList(("RUFF",)),
            config=PROFILE,
            fix=partial(relinted, found.files),
        ),
        types(context, found.files),
        *tests(context),
        *(rule_unit(check, row, found) for check, row in RULES.items()),
        *unused_units(found),
        *imports(context),
        *mutation(context, found.sources),
        duplication(context, "python"),
        volume("py,pyw"),
    ))


LANGUAGE: Final = Package(
    "python",
    tools,
    units,
    toolchain,
    generated=workspace_lock,
    config=FrozenList((f"{PACKAGE}/{CONFIG}/**",)),
)
