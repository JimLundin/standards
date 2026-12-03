import glob
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path, PurePosixPath
from typing import NotRequired, TypedDict

from ordered import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.base.decoding import DecodeError, JsonValue, decode_json, validate
from checks.base.exceptions import EXCEPTIONS, mixed_unused
from checks.base.git_index import project
from checks.base.sides import language_of, side_of
from checks.base.values import Finding, Outcome, required
from checks.gates.shared import (
    NO_UVX,
    SCC,
    docs,
    duplication,
    exceptions,
    exceptions_at,
    mode,
    read,
    ruled,
    texts,
    told,
    undecoded,
    volume,
    workflow,
)
from checks.plan.declaration import Command, Unit, Verdict
from checks.plan.verdicts import NOT_STARTED
from checks.rules.python import immutability, purity, slop
from checks.rules.python import structure as structure_rule
from checks.rules.python.mutmut import MutmutRun, filter_mutmut, mutant_metadata
from checks.rules.repository import rust_shell
from checks.rules.repository.tool_config import (
    RuffRun,
    Swept,
    basedpyright_config,
    filter_vulture,
    ruff_config,
    ruff_path,
    ruff_stale,
    vulture_paths,
)
from checks.runtime import unused
from checks.runtime.markup import XmlElement, decode_xml
from checks.runtime.process import appended, captured, printed, removed
from checks.runtime.runner import log_of
lazy from checks.base.sides import Language, Side
lazy from checks.plan.declaration import Context
lazy from checks.plan.tools import Tool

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
FULL_PROFILE = re.compile(r'register_profile\(\s*"full"')
CONFTEST = "conftest.py"
FAILURES = FrozenOrderedSet(("failure", "error"))
IMPORTS = (
    "from importlinter.cli import lint_imports_command\nlint_imports_command()"
)
ENVIRONMENT = "import sys; print(sys.executable)"
MUTMUT_SHELL = (
    "import sys; from mutmut.configuration import config;"
    " config().do_not_mutate.extend(sys.argv[1:]);"
    " from mutmut.__main__ import cli; cli(['run'])"
)
REPORTED = FrozenOrderedSet(("error", "warning"))
DIAGNOSTICS = "generalDiagnostics"


@dataclass(frozen=True, slots=True)
class Sides:
    files: FrozenList[str]
    sources: FrozenList[str]
    tests: FrozenList[str]


class Location(TypedDict):
    row: int


class RuffFinding(TypedDict):
    code: str | None
    message: str
    filename: str
    location: Location | None


class Position(TypedDict):
    line: int


class Span(TypedDict):
    start: Position


class Diagnostic(TypedDict):
    file: str
    severity: str
    message: str
    range: NotRequired[Span]
    rule: NotRequired[str]


def sides_of(context: Context) -> Sides:
    taken = context.snapshot
    found = FrozenList(
        (side, entry.path)
        for entry in (project(taken) if taken else ())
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


def locked(context: Context) -> bool:
    return Path(context.project, LOCK).is_file()


def standard(context: Context) -> str:
    return Path(context.standards, "python", PYPROJECT).as_posix()


def ruff_of(context: Context) -> FrozenList[str]:
    return FrozenList(("uvx", "-q", f"ruff@{required(context.pins, 'RUFF')}"))


def config_line(context: Context, *, excepted: bool = True) -> str:
    entries = exceptions_at(context.project).entries if excepted else ()
    return ruff_config(entries)


def ruff_base(context: Context) -> FrozenList[str]:
    if configured(context, "[tool.ruff"):
        return FrozenList()
    return FrozenList(("--config", standard(context)))


def executed(context: Context, check: str, argv: Sequence[str]) -> int:
    return appended(argv, context.project, log_of(context, check))


def formatted(context: Context, _: Sequence[str]) -> Verdict:
    try:
        excepted = config_line(context)
    except DecodeError as error:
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
    if status == NOT_STARTED:
        return NO_UVX
    return Verdict("passed" if status == 0 else "failed")


def into(context: Context, check: str, name: str, argv: Sequence[str]) -> int:
    return captured(
        argv,
        context.project,
        str(Path(context.logs, name)),
        log_of(context, check),
    )


def logged_text(context: Context, name: str) -> str:
    return Path(context.logs, name).read_bytes().decode()


def ruff_finding(context: Context, found: RuffFinding) -> Finding:
    location = found.get("location")
    return Finding(
        found.get("code") or "invalid-syntax",
        found.get("message"),
        ruff_path(found.get("filename"), context.project),
        location.get("row") if location else None,
    )


def ruff_line(finding: Finding) -> str:
    return f"{finding.path}:{finding.line}: {finding.rule} {finding.message}"


def stale_ruff(
    context: Context, defaults: str, sources: Sequence[str]
) -> Outcome | None:
    probe = FrozenList((
        *ruff_of(context),
        "check",
        *ruff_base(context),
        "--config",
        defaults,
    ))
    if into(context, "lint", "ruff-files", (*probe, "--show-files", ".")):
        return None
    status = into(
        context,
        "lint",
        "ruff-findings.json",
        (*probe, "--output-format=json", "."),
    )
    if status > 1:
        return None
    ran = RuffRun(
        logged_text(context, "ruff-files"),
        logged_text(context, "ruff-findings.json"),
        context.project,
    )
    return ruff_stale(ran, sources, exceptions_at(context.project))


def linted(
    sources: Sequence[str], context: Context, _: Sequence[str]
) -> Verdict:
    try:
        excepted = config_line(context)
        defaults = config_line(context, excepted=False)
    except DecodeError as error:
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
    if status > 1:
        return NO_UVX if status == NOT_STARTED else Verdict("failed")
    try:
        found = FrozenList(
            ruff_finding(context, item)
            for item in decode_json(
                logged_text(context, "ruff.json"), list[RuffFinding]
            )
        )
        stale = (
            stale_ruff(context, defaults, sources)
            if Path(context.project, EXCEPTIONS).is_file()
            and defaults != excepted
            else Outcome()
        )
    except DecodeError as error:
        return undecoded(context, "lint", error)
    if stale is None:
        return Verdict("failed")
    return told(
        context,
        "lint",
        Outcome(
            FrozenList((*(ruff_line(item) for item in found), *stale.lines)),
            max(status, stale.status),
            findings=found + stale.findings,
        ),
    )


def types_config(context: Context) -> str | None:
    if configured(context, "[tool.basedpyright]"):
        return PYPROJECT
    root = Path(context.project).as_posix()
    path = standard(context)
    try:
        config = basedpyright_config(
            path, Path(path).read_text("utf-8"), (f"{root}/src", root)
        )
    except (DecodeError, KeyError) as error:
        _ = Path(log_of(context, "types")).write_text(
            f"types: {error}\n", encoding="utf-8"
        )
        return None
    _ = Path(context.logs, "pyrightconfig.json").write_text(
        f"{config}\n", encoding="utf-8"
    )
    return Path(context.logs).as_posix()


def line_of(span: Span | None) -> int | None:
    if span is None:
        return None
    start = span.get("start")
    return start.get("line") + 1


def diagnosed(context: Context, found: Diagnostic) -> Finding:
    return Finding(
        found.get("rule") or "types",
        found.get("message"),
        ruff_path(found.get("file"), context.project),
        line_of(found.get("range")),
    )


def typed(files: Sequence[str], context: Context, _: Sequence[str]) -> Verdict:
    config = types_config(context)
    if config is None:
        return Verdict("failed")
    probe = into(
        context,
        "types",
        "environment",
        ("uv", "run", "--frozen", "-q", "python", "-c", ENVIRONMENT),
    )
    if probe == NOT_STARTED:
        return NO_UV
    if probe:
        return Verdict("failed")
    status = into(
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
    )
    if status == NOT_STARTED:
        return NO_UVX
    try:
        report = decode_json(
            logged_text(context, "basedpyright.json"), Mapping[str, JsonValue]
        )
        diagnostics = validate(report.get(DIAGNOSTICS), list[Diagnostic])
    except DecodeError as error:
        return undecoded(context, "types", error)
    found = FrozenList(
        diagnosed(context, item)
        for item in diagnostics
        if item.get("severity") in REPORTED
    )
    return told(
        context,
        "types",
        Outcome(
            FrozenList(ruff_line(item) for item in found),
            status,
            findings=found,
        ),
    )


def types(context: Context, files: Sequence[str]) -> Unit:
    return Unit(
        "types",
        "commit",
        "project",
        partial(typed, files) if locked(context) else NO_LOCK,
        tools=FrozenList(("BASEDPYRIGHT",)),
    )


def thorough(context: Context) -> FrozenList[str]:
    taken = context.snapshot
    conftests = FrozenList(
        found
        for entry in (project(taken) if taken else ())
        if PurePosixPath(entry.path).name == CONFTEST
        and (found := Path(context.project, entry.path)).is_file()
    )
    profiled = any(
        FULL_PROFILE.search(line)
        for found in conftests
        for line in found.read_bytes().decode(errors="replace").splitlines()
    )
    return FrozenList((
        "-m",
        "",
        *(("--hypothesis-profile=full",) if profiled else ()),
    ))


def testcases(element: XmlElement) -> FrozenList[XmlElement]:
    return FrozenList((
        *((element,) if element.tag == "testcase" else ()),
        *(case for child in element.children for case in testcases(child)),
    ))


def failed_case(cwd: str, case: XmlElement, outcome: XmlElement) -> Finding:
    found = case.attributes
    test = "::".join(filter(None, (found.get("classname"), found.get("name"))))
    line = found.get("line")
    return Finding(
        f"pytest:{outcome.tag}",
        f"{test}: {outcome.attributes.get('message', '')}",
        ruff_path(file, cwd) if (file := found.get("file")) else None,
        int(line) + 1 if line and line.isdigit() else None,
    )


def failures(cwd: str, report: str) -> FrozenList[Finding]:
    return FrozenList(
        failed_case(cwd, case, outcome)
        for case in testcases(decode_xml(report))
        for outcome in case.children
        if outcome.tag in FAILURES
    )


def pytested(
    context: Context,
    check: str,
    runner: Sequence[str],
    arguments: Sequence[str],
) -> Verdict | None:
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
    if status == NOT_STARTED:
        return NO_UV
    try:
        found = (
            failures(
                context.project, report.read_bytes().decode(errors="replace")
            )
            if status and report.is_file()
            else FrozenList[Finding]()
        )
    except DecodeError as error:
        return undecoded(context, check, error)
    return Verdict("failed", findings=found) if status else None


def tested(context: Context, _: Sequence[str]) -> Verdict:
    return pytested(context, "test", (), ()) or Verdict("passed")


def measured(context: Context, _: Sequence[str]) -> Verdict:
    ran = pytested(
        context, "test-release", ("coverage", "run", "-m"), thorough(context)
    )
    if ran is not None:
        return ran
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


def survived(context: Context, sources: Sequence[str], log: Path) -> Outcome:
    ran = MutmutRun(
        logged_text(context, "mutmut-results"),
        read(context.project, log.as_posix()) or "",
        texts(context.project, map(mutant_metadata, sources)),
    )
    outcome = filter_mutmut(ran, sources, exceptions_at(context.project))
    return replace(outcome, status=1 if outcome.lines else 0)


def shell_only(context: Context, sources: Sequence[str]) -> FrozenList[str]:
    cores = purity.core_modules(read(context.project, PYPROJECT))
    return FrozenList(path for path in sources if purity.in_shell(path, cores))


def mutmut_run(shell: Sequence[str]) -> FrozenList[str]:
    if not shell:
        return FrozenList((*UV_RUN, "mutmut", "run"))
    patterns = FrozenList(map(glob.escape, shell))
    return FrozenList((*UV_RUN, "python", "-c", MUTMUT_SHELL, *patterns))


def mutated(
    sources: Sequence[str], context: Context, _packages: Sequence[str]
) -> Verdict:
    try:
        shell = shell_only(context, sources)
    except DecodeError as error:
        return undecoded(context, "mutation", error)
    probe = executed(context, "mutation", (*UV_RUN, "python", "-c", FORK))
    if probe == NOT_STARTED:
        return NO_UV
    if probe:
        return NO_FORK
    removed(Path(context.project, "mutants").as_posix())
    run_log = Path(context.logs, "mutmut-run")
    status = appended(mutmut_run(shell), context.project, str(run_log))
    with Path(log_of(context, "mutation")).open("ab") as log:
        _ = log.write(run_log.read_bytes())
    if status or into(
        context, "mutation", "mutmut-results", (*UV_RUN, "mutmut", "results")
    ):
        return Verdict("failed")
    mutable = FrozenList(path for path in sources if path not in shell)
    return ruled(
        context, "mutation", partial(survived, context, mutable, run_log)
    )


def mutation(context: Context, sources: Sequence[str]) -> Unit:
    return Unit(
        "mutation",
        "release",
        "project",
        partial(mutated, sources) if locked(context) else NO_LOCK,
    )


def structured(root: str, files: Sequence[str]) -> Outcome:
    return structure_rule.run(texts(root, files), exceptions_at(root))


def immutable(root: str, files: Sequence[str]) -> Outcome:
    return immutability.run(texts(root, files), exceptions_at(root))


def pure(root: str, files: Sequence[str]) -> Outcome:
    return purity.run(
        read(root, PYPROJECT), texts(root, files), exceptions_at(root)
    )


def shell_limit(root: str, files: Sequence[str]) -> Outcome:
    return rust_shell.python_run(
        read(root, PYPROJECT), texts(root, files), exceptions_at(root)
    )


def shell_share(root: str, files: Sequence[str]) -> Outcome:
    return rust_shell.python_share_run(
        read(root, PYPROJECT), texts(root, files), exceptions_at(root)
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


def scanned(
    files: Sequence[str], context: Context, _: Sequence[str]
) -> Verdict:
    if not files:
        return ruled(
            context,
            "slop",
            lambda: slop.run("", (), exceptions_at(context.project)),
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
            Path(
                context.standards, "python", "slop", "sgconfig.yml"
            ).as_posix(),
            "--json=stream",
            "--include-metadata",
            "--",
            *files,
        ),
    )
    if status == NOT_STARTED:
        return NO_UVX
    if status:
        return Verdict("failed")
    report = logged_text(context, "ast-grep-findings.jsonl")
    return ruled(
        context,
        "slop",
        lambda: slop.run(report, files, exceptions_at(context.project)),
    )


def vultured(side: Side, paths: Sequence[str], cwd: str) -> Outcome:
    found = unused.findings(side, paths)
    if found is None:
        return Outcome(status=1)
    excepted = exceptions_at(cwd)
    paired = side == "sources" and mixed_unused(excepted.entries, paths)
    other = unused.findings("tests", paths) if paired else None
    report = "".join(f"{line}\n" for line in found)
    swept = Swept(side, FrozenList(paths), report, other)
    outcome = filter_vulture(
        swept, texts(cwd, vulture_paths(paths, excepted)), excepted
    )
    failed = bool(outcome.lines) or (paired and other is None)
    return replace(outcome, status=1 if failed else 0)


def swept(
    check: str,
    side: Side,
    files: Sequence[str],
    context: Context,
    _: Sequence[str],
) -> Verdict:
    try:
        outcome = vultured(side, files, context.project)
    except DecodeError as error:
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
    argv = (
        ("uv", "run", "--frozen", "-q", "python", "-c", IMPORTS)
        if locked(context)
        else (
            "uvx",
            "-q",
            "--from",
            f"import-linter=={required(context.pins, 'IMPORT_LINTER')}",
            "lint-imports",
        )
    )
    return FrozenList((
        Unit(
            "imports",
            "commit",
            "project",
            Command(FrozenList(argv)),
            tools=FrozenList(("IMPORT_LINTER",)),
        ),
    ))


def tools(_: str) -> FrozenList[Tool]:
    return FrozenList((SCC,))


def units(context: Context) -> FrozenList[Unit]:
    found = sides_of(context)
    return FrozenList((
        exceptions("python"),
        workflow(context),
        docs("doc-links", context),
        docs("glossary", context),
        mode(context),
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
        rule("purity", found.files),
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
        mutation(context, found.sources),
        duplication(context, "python"),
        volume("py,pyw"),
    ))


@dataclass(frozen=True, slots=True)
class PythonGate:
    language: Language = "python"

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
    def generated(_: Context, /) -> str | None:
        return ""

    @staticmethod
    def units(context: Context, /) -> FrozenList[Unit]:
        return units(context)


GATE = PythonGate()
