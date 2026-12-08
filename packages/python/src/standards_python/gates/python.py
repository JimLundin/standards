import glob
import hashlib
import posixpath
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import partial
from importlib.resources import files
from pathlib import Path

from checks.base.git_index import project_entries
from checks.base.schema import InvalidInputError, JsonValue, Malformed
from checks.base.sides import language_of, side_of
from checks.base.values import Finding, Outcome, Verdict, posix, required
from checks.gates.shared import (
    NO_UVX,
    SCC,
    Standard,
    docs,
    duplication,
    exceptions,
    exceptions_at,
    mode,
    parts,
    read,
    ruled,
    stopping,
    texts,
    told,
    undecoded,
    volume,
    workflow,
)
from checks.gates.shared import files as indexed
from checks.plan.declaration import Command, Unit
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
from checks.runtime.decoder import decode_json, decode_toml, optional, validate
from checks.runtime.markup import decode_xml
from checks.runtime.package import Package, Readers
from checks.runtime.process import appended, captured, printed, removed, run
from checks.runtime.runner import log_of
from ordered.types import FrozenList, FrozenOrderedDict
lazy from checks.base.git_index import Entry, Snapshot
lazy from checks.base.schema import Records, Wanted
lazy from checks.base.sides import Side
lazy from checks.plan.declaration import Context
lazy from checks.plan.tools import Tool
lazy from checks.runtime.schemas import Kinds

from standards_python.gates import unused
from standards_python.rules import immutability, policy, purity, pyproject, slop
from standards_python.rules import shell as python_shell
from standards_python.rules import structure as structure_rule
from standards_python.rules.dependencies import (
    dependency_roots,
    distribution,
    entry_points,
    path_sources,
    use_of,
    workspace_names,
    workspace_sourced,
)
from standards_python.rules.drift import (
    PYTHON,
    PYTHON_STANDARD,
    SLOP_CONFIG,
    python_drift,
    python_wanted,
)
from standards_python.rules.mutmut import (
    MutmutJudgement,
    MutmutMetadata,
    MutmutRun,
    judge_mutmut,
    module_findings,
    mutant_metadata,
    mutant_patterns,
    mutmut_outcome,
)
from standards_python.rules.pyproject import Pyproject, load_pyproject
from standards_python.rules.python_commands import (
    conftests,
    import_linter,
    release_arguments,
)
from standards_python.rules.python_source import source
from standards_python.rules.reach import Located, Module, located, reached
from standards_python.rules.slop import AST_GREP_RECORD, AstGrepRecord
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
from standards_python.rules.vulture import (
    Swept,
    pairs_tests,
    swept_outcome,
    vulture_paths,
)
lazy from standards_python.rules.dependencies import Use

KINDS: Kinds = schemas.KINDS | FrozenOrderedDict((
    schemas.declared(AST_GREP_RECORD, AstGrepRecord),
    schemas.declared(pyproject.PYPROJECT, Pyproject),
))
HOME = Path(str(files("standards_python"))).as_posix()
STANDARD_POLICY = Standard(
    replace(PYTHON, home=HOME),
    python_drift,
    python_wanted,
    Readers(policy.parse, policy.findings, policy.suppressions),
)


def known(wanted: Sequence[Wanted]) -> Records:
    return schemas.known(KINDS, wanted)


LOCK = "uv.lock"
PYPROJECT = "pyproject.toml"
CONTRACTS = ".importlinter"
NO_LOCK = Verdict("skipped", "no uv.lock")
NO_UV = Verdict("skipped", "uv not installed", "install uv")
NO_FORK = Verdict(
    "skipped", "mutmut needs os.fork", "run it on Linux, macOS or WSL"
)
UV_RUN = FrozenList(("uv", "run", "--frozen", "-q"))
FORK = "import os; os.fork"
ENVIRONMENT = "import sys; print(sys.executable)"
MUTMUT_SHELL = (
    "import sys; from mutmut.configuration import config;"
    " given = sys.argv[1:]; split = given.index('--');"
    " config().do_not_mutate.extend(given[:split]);"
    " from mutmut.__main__ import cli; cli(['run', *given[split + 1:]])"
)
NOTHING_MATCHES = b"Filtered for specific mutants, but nothing matches"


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


def workspace(project: str) -> str:
    try:
        found = run("uv", "workspace", "dir", cwd=project)
    except OSError:
        return project
    root = found.stdout.strip()
    return root if found.returncode == 0 and root else project


def lock_of(context: Context) -> Path:
    own = Path(context.project, LOCK)
    return own if own.is_file() else Path(workspace(context.project), LOCK)


def locked(context: Context) -> bool:
    return lock_of(context).is_file()


def workspace_lock(context: Context) -> str:
    lock = lock_of(context)
    if lock.parent == Path(context.project) or not lock.is_file():
        return ""
    return hashlib.sha256(lock.read_bytes()).hexdigest()


STANDARD = Path(HOME, PYTHON_STANDARD).as_posix()


def ruff_of(context: Context) -> FrozenList[str]:
    return FrozenList(("uvx", "-q", f"ruff@{required(context.pins, 'RUFF')}"))


def config_line(context: Context, *, excepted: bool = True) -> str:
    entries = exceptions_at(context.project).entries if excepted else ()
    return ruff_config(entries)


def ruff_base(context: Context) -> FrozenList[str]:
    if configured(context, "[tool.ruff"):
        return FrozenList()
    return FrozenList(("--config", STANDARD))


def executed(context: Context, check: str, argv: Sequence[str]) -> int:
    return appended(argv, context.project, log_of(context, check))


@stopping
def formatted(context: Context, _: Sequence[str]) -> Verdict:
    try:
        excepted = config_line(context)
    except InvalidInputError as error:
        return undecoded(context, "format", error)
    status = executed(
        context,
        "format",
        (
            *ruff_of(context),
            "format",
            *ruff_base(context),
            "--config",
            excepted,
            "--check",
            ".",
        ),
    )
    return exited(status, NO_UVX)


def into(context: Context, check: str, name: str, argv: Sequence[str]) -> int:
    return captured(
        argv,
        context.project,
        str(Path(context.logs, name)),
        log_of(context, check),
    )


def logged_text(context: Context, name: str) -> str:
    return Path(context.logs, name).read_bytes().decode()


def stale_ruff(
    context: Context, defaults: str, sources: Sequence[str]
) -> Outcome:
    probe = FrozenList((
        *ruff_of(context),
        "check",
        *ruff_base(context),
        "--config",
        defaults,
    ))
    files = into(context, "lint", "ruff-files", (*probe, "--show-files", "."))
    succeeded(files, FAILED)
    status = into(
        context,
        "lint",
        "ruff-findings.json",
        (*probe, "--output-format=json", "."),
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


@stopping
def linted(
    sources: Sequence[str], context: Context, _: Sequence[str]
) -> Verdict:
    try:
        excepted = config_line(context)
        defaults = config_line(context, excepted=False)
    except InvalidInputError as error:
        return undecoded(context, "lint", error)
    status = into(
        context,
        "lint",
        "ruff.json",
        (
            *ruff_of(context),
            "check",
            *ruff_base(context),
            "--config",
            excepted,
            "--output-format=json",
            ".",
        ),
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
        "commit",
        "project",
        partial(typed, files) if locked(context) else NO_LOCK,
        tools=FrozenList(("BASEDPYRIGHT",)),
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
def tested(context: Context, _: Sequence[str]) -> Verdict:
    pytested(context, "test", (), ())
    return Verdict("passed")


@stopping
def measured(context: Context, _: Sequence[str]) -> Verdict:
    pytested(
        context, "test-release", ("coverage", "run", "-m"), thorough(context)
    )
    status = executed(
        context, "test-release", (*UV_RUN, "python", "-m", "coverage", "report")
    )
    return Verdict("passed" if status == 0 else "failed")


def tests(context: Context) -> FrozenList[Unit]:
    if not locked(context):
        return FrozenList((Unit("test", "step", "project", NO_LOCK),))
    return FrozenList((
        Unit("test", "step", "project", tested, last="step"),
        Unit("test-release", "release", "project", measured),
    ))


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
    )
    return judge_mutmut(ran, modules, exceptions_at(context.project))


def mutation_verdict(
    context: Context, judged: MutmutJudgement, modules: Sequence[str]
) -> Verdict:
    outcome = mutmut_outcome(judged)
    verdict = told(
        context, "mutation", replace(outcome, status=1 if outcome.lines else 0)
    )
    if verdict.status == "passed":
        return verdict
    owned = module_findings(judged, modules)
    return replace(
        verdict,
        passed=FrozenList(
            module for module, found in owned.items() if not found
        ),
        owned=FrozenOrderedDict(
            (module, found) for module, found in owned.items() if found
        ),
    )


def shell_only(context: Context, sources: Sequence[str]) -> FrozenList[str]:
    cores = purity.core_modules(pyproject_at(context.project))
    return FrozenList(path for path in sources if purity.in_shell(path, cores))


def mutmut_run(shell: Sequence[str], modules: Sequence[str]) -> FrozenList[str]:
    names = mutant_patterns(modules)
    if not shell:
        return FrozenList((*UV_RUN, "mutmut", "run", *names))
    patterns = FrozenList(map(glob.escape, shell))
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
    status = appended(mutmut_run(shell, modules), context.project, str(run_log))
    told_run = run_log.read_bytes()
    with Path(log_of(context, "mutation")).open("ab") as log:
        _ = log.write(told_run)
    if NOTHING_MATCHES in told_run:
        return Verdict("passed")
    succeeded(status, FAILED)
    mutable = FrozenList(path for path in modules if path not in shell)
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
            "release",
            "modules",
            partial(mutated, sources) if locked(context) else NO_LOCK,
            packages=FrozenList(sources),
            reached=reach_inputs,
        ),
    ))


def pyproject_at(root: str) -> Pyproject | Malformed | None:
    return optional(decode_toml, read(root, PYPROJECT), Pyproject)


def structured(root: str, files: Sequence[str]) -> Outcome:
    return structure_rule.run(texts(root, files), exceptions_at(root))


def immutable(root: str, files: Sequence[str]) -> Outcome:
    return immutability.run(texts(root, files), exceptions_at(root))


def workspace_members(project: str) -> FrozenOrderedDict[str, str]:
    try:
        found = run("uv", "workspace", "list", "--paths", cwd=project)
    except OSError:
        return FrozenOrderedDict()
    listed = found.stdout.splitlines() if found.returncode == 0 else ()
    return FrozenOrderedDict(
        (load_pyproject(pyproject_at(path)).project.name, path)
        for path in listed
        if path
    )


def dependencies(root: str) -> FrozenList[Path]:
    own = pyproject_at(root)
    members = (
        workspace_members(root)
        if workspace_sourced(own)
        else FrozenOrderedDict[str, str]()
    )
    return FrozenList(
        Path(root, found) for found in dependency_roots(own, members)
    )


def trusted_cores(root: str) -> FrozenList[str]:
    return FrozenList(
        module
        for dependency in dependencies(root)
        for module in purity.core_modules(pyproject_at(dependency.as_posix()))
    )


def purity_inputs(context: Context) -> str | None:
    try:
        found = dependencies(context.project)
    except InvalidInputError:
        return None
    return digest((
        fingerprint(indexed(project_entries(context.snapshot))),
        *(
            hashlib.sha256(pyproject.read_bytes()).hexdigest()
            for dependency in found
            if (pyproject := dependency / PYPROJECT).is_file()
        ),
    ))


def pure(root: str, files: Sequence[str]) -> Outcome:
    return purity.run(
        pyproject_at(root),
        texts(root, files),
        exceptions_at(root),
        trusted_cores(root),
    )


def shell_limit(root: str, files: Sequence[str]) -> Outcome:
    return python_shell.run(
        pyproject_at(root), texts(root, files), exceptions_at(root)
    )


def shell_share(root: str, files: Sequence[str]) -> Outcome:
    return python_shell.share_run(
        pyproject_at(root), texts(root, files), exceptions_at(root)
    )


RULES = FrozenOrderedDict[str, Callable[[str, Sequence[str]], Outcome]]({
    "immutability": immutable,
    "purity": pure,
    "shell": shell_limit,
    "shell-share": shell_share,
    "structure": structured,
})


def checked(
    check: str, files: Sequence[str], context: Context, _: Sequence[str]
) -> Verdict:
    return ruled(
        context, check, partial(required(RULES, check), context.project, files)
    )


def rule(check: str, files: Sequence[str], side: Side | None = None) -> Unit:
    return Unit(
        check, "commit", "project", partial(checked, check, files), side=side
    )


@stopping
def scanned(
    files: Sequence[str], context: Context, _: Sequence[str]
) -> Verdict:
    if not files:
        return ruled(
            context,
            "slop",
            lambda: slop.run("", (), exceptions_at(context.project), known(())),
        )
    status = into(
        context,
        "slop",
        "ast-grep-findings.jsonl",
        (
            "uvx",
            "-q",
            "--from",
            f"ast-grep-cli=={required(context.pins, 'AST_GREP')}",
            "ast-grep",
            "scan",
            "--config",
            Path(HOME, SLOP_CONFIG).as_posix(),
            "--json=stream",
            "--include-metadata",
            "--",
            *files,
        ),
    )
    succeeded(started(status, NO_UVX), FAILED)
    report = logged_text(context, "ast-grep-findings.jsonl")
    return ruled(
        context,
        "slop",
        lambda: slop.run(
            report,
            files,
            exceptions_at(context.project),
            known(slop.wanted(report)),
        ),
    )


def folder_of(taken: Snapshot) -> str:
    return taken.prefix.rstrip("/") or "."


def inside(folder: str, path: str) -> str | None:
    if folder == ".":
        return path
    prefix = f"{folder}/"
    return path.removeprefix(prefix) if path.startswith(prefix) else None


def python_entries(
    taken: Snapshot, folder: str, side: Side
) -> FrozenList[Entry]:
    return FrozenList(
        entry
        for entry in taken.worktree
        if (inner := inside(folder, entry.path)) is not None
        and language_of(inner) == "python"
        and side_of(inner) == side
    )


def dependency_folders(context: Context, taken: Snapshot) -> FrozenList[str]:
    root = Path(taken.root).resolve()
    return FrozenList(
        found.relative_to(root).as_posix() or "."
        for dependency in dependencies(context.project)
        if (found := dependency.resolve()).is_relative_to(root)
    )


def manifest_folder(path: str) -> str:
    return posixpath.dirname(path) or "."


def manifest_folders(taken: Snapshot, folder: str) -> FrozenList[str]:
    found = FrozenList(
        manifest_folder(entry.path)
        for entry in taken.worktree
        if posixpath.basename(entry.path) == PYPROJECT
    )
    return FrozenList(other for other in found if other != folder)


def reaches(
    declared: Pyproject | None, dependent: str, folder: str, name: str
) -> bool:
    wanted = distribution(name)
    return wanted in workspace_names(declared) or any(
        found == wanted
        and posixpath.normpath(posixpath.join(dependent, path)) == folder
        for found, path in path_sources(declared)
    )


def dependent_use(
    taken: Snapshot, dependent: str, folder: str, name: str
) -> Use | None:
    declared = pyproject_at(Path(taken.root, dependent).as_posix())
    if isinstance(declared, Malformed):
        return None
    return (
        use_of(declared, name)
        if reaches(declared, dependent, folder, name)
        else None
    )


def dependents(
    taken: Snapshot, folder: str, name: str
) -> Iterator[tuple[str, Use]]:
    for dependent in manifest_folders(taken, folder):
        if use := dependent_use(taken, dependent, folder, name):
            yield dependent, use


def called_side(use: Use) -> Side:
    return "sources" if use == "runtime" else "tests"


def own_callers(taken: Snapshot, side: Side) -> FrozenList[Entry]:
    if side != "tests":
        return FrozenList()
    return python_entries(taken, folder_of(taken), "sources")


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
        posixpath.relpath(entry.path, folder_of(taken))
        for entry in caller_entries(context, side)
    )


def loaded(root: str, paths: Sequence[str]) -> FrozenList[tuple[str, str]]:
    declared = entry_points(pyproject_at(root))
    return FrozenList(
        (posix(path), attribute)
        for path in paths
        for module, attribute in declared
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
            if posixpath.basename(entry.path) == PYPROJECT
        )
        return digest((
            fingerprint(indexed(project_entries(context.snapshot))),
            fingerprint(indexed(found)),
            fingerprint(indexed(manifests)),
        ))

    return inputs


def vultured(side: Side, paths: Sequence[str], context: Context) -> Outcome:
    cwd = context.project
    reached = callers(context, side)
    entered = loaded(cwd, paths)
    found = unused.findings(side, paths, reached, entered)
    if found is None:
        return Outcome(status=1)
    excepted = exceptions_at(cwd)
    paired = pairs_tests(side, excepted.entries, paths)
    other = (
        unused.findings("tests", paths, callers(context, "tests"), entered)
        if paired
        else None
    )
    report = "".join(f"{line}\n" for line in found)
    swept = Swept(side, FrozenList(paths), report, other)
    sources = texts(cwd, vulture_paths(paths, excepted))
    return swept_outcome(swept, sources, excepted, paired=paired)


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
        "commit",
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
            "commit",
            "project",
            Command(argv),
            tools=FrozenList(("IMPORT_LINTER",)),
        ),
    ))


def tools(_: str) -> FrozenList[Tool]:
    return FrozenList((SCC,))


def units(context: Context) -> FrozenList[Unit]:
    found = sides_of(context)
    return FrozenList((
        exceptions(STANDARD_POLICY, KINDS),
        workflow(context),
        docs("doc-links", context),
        docs("glossary", context),
        mode(context),
        parts(context),
        Unit(
            "format",
            "commit",
            "project",
            formatted,
            tools=FrozenList(("RUFF",)),
        ),
        Unit(
            "lint",
            "commit",
            "project",
            partial(linted, found.files),
            tools=FrozenList(("RUFF",)),
        ),
        types(context, found.files),
        *tests(context),
        rule("immutability", found.files),
        replace(rule("purity", found.files), inputs=purity_inputs),
        rule("shell", found.sources, "sources"),
        rule("shell-share", found.sources, "sources"),
        Unit(
            "slop",
            "commit",
            "project",
            partial(scanned, found.files),
            tools=FrozenList(("AST_GREP",)),
        ),
        rule("structure", found.files),
        *unused_units(found),
        *imports(context),
        *mutation(context, found.sources),
        duplication(context, "python"),
        volume("py,pyw"),
    ))


@dataclass(frozen=True, slots=True)
class PythonPlanning:
    @staticmethod
    def tools(standards: str, /) -> FrozenList[Tool]:
        return tools(standards)


@dataclass(frozen=True, slots=True)
class PythonShell:
    @staticmethod
    def toolchain(context: Context, /) -> str:
        python = (
            "uv",
            "run",
            "--frozen" if locked(context) else "--no-project",
        )
        return " ".join((
            printed(("uv", "--version"), context.project),
            printed((*python, "-q", "python", "-V"), context.project),
        ))

    @staticmethod
    def packages(_: Context, /) -> FrozenOrderedDict[str, str]:
        return FrozenOrderedDict()

    @staticmethod
    def generated(context: Context, /) -> str | None:
        return workspace_lock(context)

    @staticmethod
    def unready(_: str, _pins: Mapping[str, str], /) -> None:
        return None


@dataclass(frozen=True, slots=True)
class PythonGate:
    @staticmethod
    def units(context: Context, /) -> FrozenList[Unit]:
        return units(context)


LANGUAGE = Package("python", PythonPlanning(), PythonShell(), PythonGate())
