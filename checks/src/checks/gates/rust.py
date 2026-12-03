import json
import os
import re
import sys
import tempfile
from dataclasses import dataclass, field, replace
from functools import partial
from itertools import starmap
from pathlib import Path
lazy from collections.abc import Sequence

from ordered import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.base.decoding import DecodeError, decode_json, decode_toml
from checks.base.exceptions import EXCEPTIONS, FLAKY, exceptions_in
from checks.base.git_index import project
from checks.base.values import Finding, Inputs, required
from checks.gates.shared import (
    SCC,
    Prepare,
    Rule,
    docs,
    duplication,
    exceptions,
    files,
    mode,
    read,
    ruled,
    sha256,
    undecoded,
    volume,
    workflow,
)
from checks.plan import units
from checks.plan.declaration import Command, Unit, Verdict
from checks.plan.suites import SUITES, load
from checks.plan.tools import Tool
from checks.rules.repository import rust_shell
from checks.rules.repository.tool_config import nextest_config
from checks.rules.rust import rust_api, rust_core, rust_layers
from checks.rules.rust.attribution import ANSI, Evidence, passed
from checks.rules.rust.cargo import (
    CompilerMessage,
    DiagnosticSpan,
    cargo_records,
    read_metadata,
    relative,
    workspace,
)
from checks.rules.rust.clippy import clippy_config, rendered
from checks.rules.rust.rust_config import CargoLints, CargoManifest
from checks.rules.rust.rust_test_evidence import (
    flaky_request,
    flaky_run,
    mutation_request,
    mutation_run,
)
from checks.runtime.git import worktree
from checks.runtime.markup import XmlElement, decode_xml
from checks.runtime.process import (
    NOT_STARTED,
    appended,
    captured,
    inherited,
    present,
    printed,
    run,
)
from checks.runtime.runner import log_of
lazy from checks.base.sides import Language
lazy from checks.plan.declaration import Context
lazy from checks.plan.results import Tier
lazy from checks.rules.rust.cargo import Diagnostic

MANIFEST = "Cargo.toml"
METADATA = "metadata.json"
CORE_TARGET = "wasm32v1-none"
UNLISTED = "cargo metadata failed"
UNINSTALLED = "may not be installed"
TOOLCHAINS = FrozenList(("rust-toolchain", "rust-toolchain.toml"))
CLIPPY_CONFIGS = FrozenList(("clippy.toml", ".clippy.toml"))
RUSTFMT_CONFIGS = FrozenList(("rustfmt.toml", ".rustfmt.toml"))
BANS = FrozenList((
    "-D",
    "clippy::disallowed_types",
    "-D",
    "clippy::disallowed_methods",
    "-D",
    "clippy::disallowed_macros",
))
FLAGS = FrozenOrderedDict({
    "allow": "-A",
    "warn": "-W",
    "deny": "-D",
    "forbid": "-F",
})
REPORTED = FrozenList(("error", "warning"))
ABORTING = "aborting due to"
EMITTED = ("warning emitted", "warnings emitted")
NO_CARGO = Verdict("skipped", "cargo not installed", "install cargo")
NO_LIBRARIES = Verdict("passed", "no libraries")
UNDESCRIBED = Verdict(
    "skipped",
    "no libraries, as cargo metadata failed",
    "make cargo metadata pass",
)
DECIDER = "rust-decisions"
DECISIONS = "decisions.jsonl"
SHELL_FILES = "shell-files.json"
PENDING = "shell-files-pending.json"
NO_DECIDER = Verdict(
    "skipped", f"{DECIDER} not installed", f"install {DECIDER}"
)
CHANGED = "measurement inputs changed since the check began"
RERUN = "rerun the check"
MEASURED = Verdict("failed", CHANGED, RERUN)
NEXTEST = "nextest"
PROPTEST = "PROPTEST_CASES"
LIBRARY = "lib.rs"
FLAKY_RUNS = FrozenOrderedSet(("flakyFailure", "flakyError"))
TEST_OUTCOMES = FrozenOrderedDict({
    "failure": "nextest:failure",
    "error": "nextest:error",
    **dict.fromkeys(FLAKY_RUNS, "nextest:flaky"),
})
FLAKY_LINE = re.compile(r"^ *FLAKY ", re.MULTILINE)
MUTANTS = "cargo-mutants"
MACHETE = "cargo-machete"
NO_MUTANTS = Verdict(
    "skipped", f"{MUTANTS} not installed", f"install {MUTANTS}"
)
NO_MACHETE = Verdict(
    "skipped", f"{MACHETE} not installed", f"install {MACHETE}"
)
MISSING_TOOLS = FrozenOrderedDict({
    "cargo": NO_CARGO,
    DECIDER: NO_DECIDER,
    MUTANTS: NO_MUTANTS,
    MACHETE: NO_MACHETE,
})
UNREAD_SHELL = Verdict("failed", "could not read the shell files")
MUTATED = FrozenOrderedSet((0, 2, 3))
MUTANTS_PROFILE = re.compile(r"^\[profile\.mutants\]", re.MULTILINE)


@dataclass(frozen=True, slots=True)
class Trees:
    project: str | None
    standards: str | None


@dataclass(frozen=True, slots=True)
class Layers:
    libraries: FrozenList[str] = field(default_factory=FrozenList)
    problem: str | None = None


@dataclass(frozen=True, slots=True)
class TestRun:
    findings: FrozenList[Finding] = field(default_factory=FrozenList)
    flaky: bool = False


def cargo(pin: str, command: str, tier: Tier = "commit") -> Tool:
    return Tool(
        pin,
        FrozenList(("cargo", command, "--version")),
        f"cargo install --locked cargo-{command}@{{}}",
        tier,
    )


def tools(standards: str) -> FrozenList[Tool]:
    return FrozenList((
        cargo("NEXTEST", "nextest"),
        Tool(
            "SCCACHE",
            FrozenList(("sccache", "--version")),
            "cargo install --locked sccache@{}",
        ),
        Tool(
            "RUST_DECISIONS",
            FrozenList(("rust-decisions", "--version")),
            f"cargo install --locked --path {standards}/rust/measure",
        ),
        cargo("CARGO_MUTANTS", "mutants", "release"),
        cargo("CARGO_MACHETE", "machete", "release"),
        SCC,
    ))


def existing(context: Context, names: Sequence[str]) -> str | None:
    return next(
        (name for name in names if Path(context.project, name).exists()), None
    )


def uninstalled(*programs: str) -> Verdict | None:
    environ = inherited()
    return next(
        (
            required(MISSING_TOOLS, program)
            for program in ("cargo", *programs)
            if not present(program, environ)
        ),
        None,
    )


def cargo_of(context: Context) -> FrozenList[str]:
    if existing(context, TOOLCHAINS):
        return FrozenList(("cargo",))
    return FrozenList(("cargo", "+nightly"))


def toolchain(context: Context) -> str:
    cargo = cargo_of(context)
    rustc = FrozenList(word.replace("cargo", "rustc") for word in cargo)
    return "\n".join((
        printed((*cargo, "-V"), context.project),
        printed((*rustc, "-V"), context.project),
    ))


def environment(**extra: str) -> FrozenOrderedDict[str, str]:
    current = inherited()
    if current.get("RUSTC_WRAPPER") or not present("sccache", current):
        return current | extra
    _ = run("sccache", "--start-server")
    return current | {"RUSTC_WRAPPER": "sccache"} | extra


def metadata_path(context: Context) -> str:
    return Path(context.logs, METADATA).as_posix()


def described(context: Context) -> str | None:
    status = captured(
        (*cargo_of(context), "metadata", "--no-deps", "--format-version", "1"),
        context.project,
        metadata_path(context),
        str(Path(context.logs, "metadata.log")),
    )
    if status:
        return None
    return Path(metadata_path(context)).read_bytes().decode()


def layers(context: Context) -> Layers | Verdict:
    missing = uninstalled()
    if missing is not None:
        return missing
    text = described(context)
    if text is None:
        return Layers(problem=UNLISTED)
    path = metadata_path(context)
    try:
        outcome = rust_layers.run(
            (path,), Inputs(FrozenOrderedDict({path: text}))
        )
    except DecodeError as error:
        return Layers(problem=f"core-libraries: {error}")
    if outcome.status:
        return Layers(problem="\n".join(outcome.lines) or UNLISTED)
    return Layers(FrozenList(outcome.lines))


def project_files(context: Context) -> units.ProjectFiles | None:
    taken = context.snapshot
    if taken is None:
        return None
    try:
        metadata = read_metadata(described(context))
        excepted = read(context.project, EXCEPTIONS)
        packages = workspace(metadata)
        loaded = load(
            read(context.project, SUITES),
            "rust",
            FrozenList(package.name for package in packages),
            FrozenList(context.pins),
        )
    except DecodeError:
        return None
    return units.project_files(
        files(project(taken)),
        metadata,
        packages,
        loaded,
        Inputs(
            FrozenOrderedDict(
                {EXCEPTIONS: excepted} if excepted is not None else {}
            )
        ),
    )


def suite_scoped_inputs(context: Context) -> str | None:
    found = project_files(context)
    return (
        units.project_inputs(found.rust_inputs, None, found.shared)
        if found
        else None
    )


def formatting(context: Context) -> Command:
    options = (
        ()
        if existing(context, RUSTFMT_CONFIGS)
        else (
            "--",
            "--config-path",
            Path(context.standards, "rust", "rustfmt.toml").as_posix(),
        )
    )
    return Command(FrozenList((*cargo_of(context), "fmt", "--check", *options)))


def declares_lints(context: Context) -> bool:
    try:
        manifest = decode_toml(
            read(context.project, MANIFEST) or "", CargoManifest
        )
    except DecodeError:
        return False
    return "lints" in manifest or "lints" in manifest.get("workspace", {})


def fragment_lints(lints: CargoLints) -> FrozenList[str]:
    sections = (
        ("", lints.get("rust", {})),
        ("clippy::", lints.get("clippy", {})),
    )
    return FrozenList(
        word
        for prefix, section in sections
        for name, setting in section.items()
        if (
            flag := FLAGS.get(
                setting if isinstance(setting, str) else setting.get("level")
            )
        )
        is not None
        for word in (flag, f"{prefix}{name}")
    )


def lints(context: Context) -> FrozenList[str]:
    if declares_lints(context):
        return BANS
    fragment = read(
        Path(context.standards, "rust").as_posix(), "Cargo.fragment.toml"
    )
    manifest = decode_toml(fragment or "", CargoManifest)
    return fragment_lints(manifest.get("lints", CargoLints()))


def cache_root() -> Path:
    variables = inherited()
    if cache := variables.get("STANDARDS_CACHE"):
        return Path(cache)
    local = variables.get("LOCALAPPDATA")
    if local and sys.platform == "win32":
        return Path(local, "standards")
    home = variables.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(home, "standards")


def configured(context: Context, layer: str, folder: Path) -> None:
    standard = Path(context.standards, "rust", "clippy.toml")
    own = existing(context, CLIPPY_CONFIGS)
    base = Path(context.project, own) if own else standard
    config = rendered(
        clippy_config(read(base.parent.as_posix(), base.name) or ""),
        clippy_config(read(standard.parent.as_posix(), standard.name) or ""),
        core=layer == "core",
    )
    target = folder / "clippy.toml"
    folder.mkdir(parents=True, exist_ok=True)
    if target.is_file() and target.read_bytes() == config.encode():
        return
    handle, work = tempfile.mkstemp(dir=folder, prefix=".", suffix=".toml")
    with os.fdopen(handle, "wb") as written:
        _ = written.write(config.encode())
    _ = Path(work).replace(target)


def primary(message: Diagnostic) -> DiagnosticSpan | None:
    return next((span for span in message.spans if span.is_primary), None)


def compiler_messages(text: str) -> FrozenList[CompilerMessage]:
    return FrozenList(
        record
        for record in cargo_records(text.splitlines())
        if isinstance(record, CompilerMessage)
    )


def tally(message: Diagnostic) -> bool:
    return message.message.startswith(ABORTING) or message.message.endswith(
        EMITTED
    )


def clippy_finding(
    message: Diagnostic, span: DiagnosticSpan, root: str
) -> Finding:
    rule = message.code.code if message.code else "rustc"
    path = relative(span.file_name, root)
    if Path(path).is_absolute() or path.startswith("../"):
        return Finding(rule, message.message)
    return Finding(rule, message.message, path, span.line_start)


def clippy_findings(
    context: Context, messages: Sequence[CompilerMessage]
) -> FrozenList[Finding]:
    root = Path(context.project).as_posix()
    return FrozenList(
        dict.fromkeys(
            clippy_finding(message, span, root)
            for record in messages
            if (message := record.message).level in REPORTED
            and (span := primary(message)) is not None
        )
    )


def logged_text(path: str) -> str:
    found = Path(path)
    return (
        found.read_bytes().decode(errors="replace") if found.is_file() else ""
    )


def credited(
    context: Context, check: str, selected: Sequence[str]
) -> FrozenList[str]:
    try:
        metadata = read_metadata(logged_text(metadata_path(context)) or None)
    except DecodeError:
        return FrozenList()
    evidence = Evidence(
        logged_text(log_of(context, check)),
        logged_text(str(Path(context.logs, f"{check}.jsonl"))),
    )
    return passed(check, "1", evidence, selected, metadata)


def linted(context: Context, selected: Sequence[str]) -> Verdict:
    folder = Path(context.logs, "lint")
    report = Path(context.logs, "lint.jsonl")
    try:
        flags = lints(context)
        configured(context, "lint", folder)
    except DecodeError as error:
        return undecoded(context, "lint", error)
    status = captured(
        (
            *cargo_of(context),
            "clippy",
            "--workspace",
            "--keep-going",
            "--all-targets",
            "--message-format=json",
            "--",
            *flags,
        ),
        context.project,
        str(report),
        log_of(context, "lint"),
        environment(CLIPPY_CONF_DIR=folder.as_posix()),
    )
    if status == NOT_STARTED:
        return NO_CARGO
    try:
        messages = compiler_messages(logged_text(str(report)))
    except DecodeError as error:
        return undecoded(context, "lint", error)
    with Path(log_of(context, "lint")).open("ab") as log:
        _ = log.write(
            "".join(
                dict.fromkeys(
                    found.message.rendered or ""
                    for found in messages
                    if not tally(found.message)
                )
            ).encode()
        )
    found = clippy_findings(context, messages)
    if status == 0:
        return Verdict("passed", findings=found)
    return Verdict(
        "failed", findings=found, passed=credited(context, "lint", selected)
    )


def outcome_of(
    context: Context,
    check: str,
    checked: Verdict,
    selected: Sequence[str],
    *,
    completed: bool,
) -> Verdict:
    if completed and checked.status == "passed":
        return checked
    return Verdict(
        "failed",
        findings=checked.findings,
        passed=credited(context, check, selected),
    )


def cored(
    libraries: Sequence[str], context: Context, selected: Sequence[str]
) -> Verdict:
    checkout = sha256(Path(context.project).resolve().as_posix().encode())
    folder = cache_root() / "clippy" / checkout / "core"
    try:
        configured(context, "core", folder)
    except DecodeError as error:
        return undecoded(context, "core", error)
    log = log_of(context, "core")
    messages = Path(context.logs, "core.jsonl")
    status = captured(
        (
            *cargo_of(context),
            "clippy",
            "--keep-going",
            "--lib",
            "--target",
            CORE_TARGET,
            "--all-features",
            "--message-format=json",
            *(word for library in libraries for word in ("-p", library)),
            "--",
            "--cap-lints",
            "warn",
        ),
        context.project,
        str(messages),
        log,
        environment(CLIPPY_CONF_DIR=folder.as_posix()),
    )
    if status == NOT_STARTED:
        return NO_CARGO
    fix = f"rustup target add {CORE_TARGET}"
    if status and UNINSTALLED in logged_text(log):
        with Path(log).open("ab") as written:
            _ = written.write(f"{fix}\n".encode())
        return Verdict("failed", f"the {CORE_TARGET} target {UNINSTALLED}", fix)
    taken = context.snapshot
    checked = ruled(
        context,
        "core",
        (rust_core.request, rust_core.run),
        (
            metadata_path(context),
            messages.as_posix(),
            *(() if status else ("--completed",)),
            *(entry.path for entry in (project(taken) if taken else ())),
        ),
        Inputs(cwd=context.project),
    )
    return outcome_of(context, "core", checked, selected, completed=not status)


def documented(
    context: Context, environ: FrozenOrderedDict[str, str], library: str
) -> int:
    log = log_of(context, "api")
    status = appended(
        (
            *cargo_of(context),
            "rustdoc",
            "-q",
            "--lib",
            "-p",
            library,
            "--",
            "-Zunstable-options",
            "--output-format",
            "json",
            "--document-hidden-items",
        ),
        context.project,
        log,
        environ,
    )
    if status and status != NOT_STARTED:
        with Path(log).open("ab") as written:
            _ = written.write(
                f"error: could not document `{library}`\n".encode()
            )
    return status


def apis(
    libraries: Sequence[str], context: Context, selected: Sequence[str]
) -> Verdict:
    environ = environment()
    statuses = FrozenOrderedDict(
        (library, documented(context, environ, library))
        for library in libraries
    )
    if NOT_STARTED in statuses.values():
        return NO_CARGO
    built = FrozenList(name for name, status in statuses.items() if not status)
    completed = len(built) == len(libraries)
    if not built:
        return outcome_of(
            context, "api", Verdict("failed"), selected, completed=False
        )
    checked = ruled(
        context,
        "api",
        (rust_api.request, rust_api.run),
        (
            metadata_path(context),
            *(("--completed",) if completed else ()),
            *built,
        ),
        Inputs(cwd=context.project),
    )
    return outcome_of(context, "api", checked, selected, completed=completed)


def tree(directory: str) -> str | None:
    taken = worktree(directory)
    return taken.tree if taken else None


def trees(context: Context) -> Trees:
    return Trees(tree(context.project), tree(context.standards))


def began(context: Context) -> Trees | None:
    return trees(context) if context.snapshot else None


def drifted(context: Context, since: Trees | None) -> bool:
    taken = context.snapshot
    return (
        taken is not None and since is not None and since.project != taken.tree
    )


def moved(context: Context, since: Trees | None) -> bool:
    return since is not None and trees(context) != since


def changed(context: Context, check: str) -> Verdict:
    with Path(log_of(context, check)).open("ab") as log:
        _ = log.write(f"error: {CHANGED}; {RERUN}\n".encode())
    return MEASURED


def named(since: Trees) -> FrozenList[str]:
    return FrozenList((str(since.project), str(since.standards)))


def stamp(status: int, since: Trees) -> str:
    return "".join(f"{line}\n" for line in (str(status), *named(since)))


def cached(stamped: Path, since: Trees | None) -> int | None:
    if since is None or not stamped.is_file():
        return None
    match logged_text(str(stamped)).splitlines():
        case [status, *measured] if FrozenList(measured) == named(since):
            return int(status)
        case _:
            return None


def remeasured(context: Context, since: Trees | None) -> int:
    records = Path(context.logs, DECISIONS)
    stamped = Path(context.logs, f"{DECISIONS}.status")
    kept = cached(stamped, since)
    if kept is not None:
        return kept
    metadata = read_metadata(logged_text(metadata_path(context)) or None)
    status = captured(
        (DECIDER, *rust_shell.targets(metadata)),
        context.project,
        str(records),
        f"{records}.stderr",
    )
    if since is not None:
        _ = stamped.write_bytes(stamp(status, since).encode())
    return status


def measure(context: Context, check: str, since: Trees | None) -> int:
    records = Path(context.logs, DECISIONS)
    status = remeasured(context, since)
    with Path(log_of(context, check)).open("ab") as log:
        _ = log.write(Path(f"{records}.stderr").read_bytes())
        if status:
            _ = log.write(records.read_bytes())
    return status


def decided(
    context: Context,
    check: str,
    rule: tuple[Prepare, Rule],
    extra: Sequence[str] = (),
) -> Verdict:
    since = began(context)
    if drifted(context, since):
        return changed(context, check)
    try:
        status = measure(context, check, since)
    except DecodeError as error:
        return undecoded(context, check, error)
    if status:
        return Verdict("failed")
    records = Path(context.logs, DECISIONS).as_posix()
    checked = ruled(
        context,
        check,
        rule,
        (metadata_path(context), records, *extra),
        Inputs(cwd=context.project),
    )
    if moved(context, since):
        return changed(context, check)
    return checked


def shell(context: Context, selected: Sequence[str]) -> Verdict:
    missing = uninstalled(DECIDER)
    if missing is not None:
        return missing
    pending = Path(context.logs, PENDING)
    pending.unlink(missing_ok=True)
    checked = decided(
        context,
        "shell",
        (rust_shell.request, rust_shell.run),
        (pending.as_posix(),),
    )
    if checked == MEASURED:
        return checked
    if pending.is_file():
        _ = pending.replace(Path(context.logs, SHELL_FILES))
    return outcome_of(context, "shell", checked, selected, completed=True)


def shell_share(context: Context, _: Sequence[str]) -> Verdict:
    missing = uninstalled(DECIDER)
    if missing is not None:
        return missing
    return decided(
        context, "shell-share", (rust_shell.request, rust_shell.share_run)
    )


def proptest_cases(
    context: Context, *, release: bool
) -> FrozenOrderedDict[str, str]:
    if release:
        return FrozenOrderedDict({PROPTEST: "1024"})
    config = Path(context.project, ".cargo", "config.toml")
    if config.is_file() and PROPTEST.encode() in config.read_bytes():
        return FrozenOrderedDict()
    return FrozenOrderedDict({PROPTEST: "16"})


def exceptions_inputs(context: Context) -> Inputs:
    text = read(context.project, EXCEPTIONS)
    return Inputs(
        FrozenOrderedDict({EXCEPTIONS: text} if text is not None else {})
    )


def nextest_settings(context: Context, junit: Path) -> Path:
    overrides = nextest_config((), exceptions_inputs(context))
    config = Path(context.logs, "nextest.toml")
    _ = config.write_bytes(
        "".join(
            f"{line}\n"
            for line in (
                *overrides.lines,
                "[profile.default.junit]",
                f"path = {json.dumps(junit.as_posix())}",
            )
        ).encode()
    )
    return config


def package_filter(selected: Sequence[str]) -> FrozenList[str]:
    if not selected:
        return FrozenList()
    expression = " | ".join(f"package(={name})" for name in selected)
    return FrozenList(("-E", expression))


def first_outcome(case: XmlElement) -> XmlElement | None:
    return next(
        (child for child in case.children if child.tag in TEST_OUTCOMES), None
    )


def test_finding(binary: str, case: XmlElement, outcome: XmlElement) -> Finding:
    name = case.attributes.get("name", "")
    message = outcome.attributes.get(
        "message", outcome.attributes.get("type", "")
    )
    return Finding(
        required(TEST_OUTCOMES, outcome.tag), f"{binary} {name}: {message}"
    )


def test_run(text: str) -> TestRun:
    outcomes = FrozenList(
        (suite.attributes.get("name", ""), case, outcome)
        for suite in decode_xml(text).children
        if suite.tag == "testsuite"
        for case in suite.children
        if case.tag == "testcase" and (outcome := first_outcome(case))
    )
    return TestRun(
        FrozenList(starmap(test_finding, outcomes)),
        flaky=any(outcome.tag in FLAKY_RUNS for _, _, outcome in outcomes),
    )


def listed_flaky(
    context: Context, check: str, config: Path, globs: Sequence[str]
) -> Verdict | None:
    reports = FrozenList(
        (glob, Path(context.logs, f"flaky-{index}.json"))
        for index, glob in enumerate(globs)
    )
    for glob, report in reports:
        if captured(
            (
                *cargo_of(context),
                "nextest",
                "list",
                "--workspace",
                "--run-ignored",
                "all",
                "--ignore-default-filter",
                "--tool-config-file",
                f"standards:{config.as_posix()}",
                "--message-format",
                "json",
                "-E",
                f"test(#{glob})",
            ),
            context.project,
            str(report),
            log_of(context, check),
            environment(),
        ):
            return Verdict("failed")
    return ruled(
        context,
        check,
        (flaky_request, flaky_run),
        (
            log_of(context, check),
            *(
                word
                for glob, report in reports
                for word in (glob, report.as_posix())
            ),
        ),
        Inputs(cwd=context.project),
    )


def retried(context: Context, check: str, run: TestRun) -> bool:
    return run.flaky or (
        FLAKY_LINE.search(ANSI.sub("", logged_text(log_of(context, check))))
        is not None
    )


def nextested(
    context: Context, check: str, selected: Sequence[str], *, release: bool
) -> Verdict:
    junit = Path(context.logs, f"{check}.junit.xml")
    junit.unlink(missing_ok=True)
    try:
        globs = FrozenList(
            dict.fromkeys(
                exceptions_in(exceptions_inputs(context)).paths(FLAKY)
            )
        )
        config = nextest_settings(context, junit)
    except DecodeError as error:
        return undecoded(context, check, error)
    status = appended(
        (
            *cargo_of(context),
            "nextest",
            "run",
            "--workspace",
            *package_filter(selected),
            "--no-fail-fast",
            "--no-tests=warn",
            "--hide-progress-bar",
            "--status-level",
            "pass",
            "--tool-config-file",
            f"standards:{config.as_posix()}",
            "--final-status-level",
            "flaky",
            *(("--run-ignored", "all") if release else ()),
        ),
        context.project,
        log_of(context, check),
        environment(**proptest_cases(context, release=release)),
    )
    if status == NOT_STARTED:
        return NO_CARGO
    try:
        run = (
            test_run(logged_text(str(junit))) if junit.is_file() else TestRun()
        )
    except DecodeError as error:
        return undecoded(context, check, error)
    if status:
        return Verdict(
            "failed",
            findings=run.findings,
            passed=credited(context, check, selected),
        )
    stale = listed_flaky(context, check, config, globs) if globs else None
    if stale is not None and stale.status != "passed":
        return replace(stale, findings=run.findings + stale.findings)
    status = "flaky" if retried(context, check, run) else "passed"
    return Verdict(status, findings=run.findings)


def cargo_tested(context: Context, check: str, *, release: bool) -> Verdict:
    status = appended(
        (
            *cargo_of(context),
            "test",
            "--workspace",
            "--quiet",
            *(("--no-fail-fast", "--", "--include-ignored") if release else ()),
        ),
        context.project,
        log_of(context, check),
        environment(**proptest_cases(context, release=release)),
    )
    if status == NOT_STARTED:
        return NO_CARGO
    return Verdict("passed" if status == 0 else "failed")


def tested(
    runner: str,
    check: str,
    context: Context,
    selected: Sequence[str],
    *,
    release: bool,
) -> Verdict:
    if runner == NEXTEST:
        return nextested(context, check, selected, release=release)
    return cargo_tested(context, check, release=release)


def doctested(context: Context, _: Sequence[str]) -> Verdict:
    status = appended(
        (*cargo_of(context), "test", "--doc", "--quiet"),
        context.project,
        log_of(context, "doctest"),
        environment(**proptest_cases(context, release=True)),
    )
    if status == NOT_STARTED:
        return NO_CARGO
    return Verdict("passed" if status == 0 else "failed")


def runner_version(runner: str, context: Context) -> str:
    return f"{runner} {required(context.pins, 'NEXTEST')}"


def children_of(folder: Path) -> FrozenList[Path]:
    try:
        return FrozenList(folder.iterdir())
    except OSError:
        return FrozenList()


def holds_library(child: Path, *, sourced: bool) -> bool:
    inner = sourced or child.name == "src"
    return (sourced and child.name == LIBRARY) or (
        child.is_dir()
        and not child.is_symlink()
        and any(
            holds_library(found, sourced=inner) for found in children_of(child)
        )
    )


def has_library(context: Context) -> bool:
    return any(
        holds_library(child, sourced=False)
        for child in children_of(Path(context.project))
        if child.name != "target"
    )


def tests(context: Context) -> FrozenList[Unit]:
    runner = NEXTEST if present(f"cargo-{NEXTEST}", inherited()) else "test"
    version = partial(runner_version, runner)
    return FrozenList((
        Unit(
            "test",
            "step",
            "packages",
            partial(tested, runner, "test", release=False),
            last="step",
            version=version,
        ),
        Unit(
            "test-release",
            "release",
            "packages",
            partial(tested, runner, "test-release", release=True),
            version=version,
        ),
        *(
            (Unit("doctest", "release", "project", doctested),)
            if runner == NEXTEST and has_library(context)
            else ()
        ),
    ))


def unstarted(log: str) -> Verdict:
    *_, error = ("", *logged_text(log).splitlines())
    return Verdict("failed", error or None)


def mutation_options(context: Context) -> FrozenList[str]:
    if Path(context.project, ".cargo", "mutants.toml").exists():
        return FrozenList()
    manifest = read(context.project, MANIFEST) or ""
    return FrozenList((
        "--config",
        Path(context.standards, "rust", "mutants.toml").as_posix(),
        *(() if MUTANTS_PROFILE.search(manifest) else ("--profile", "test")),
    ))


def shell_exclusions(context: Context) -> FrozenList[str] | None:
    found = Path(context.logs, SHELL_FILES)
    if not found.is_file() and present(DECIDER, inherited()):
        _ = shell(context, FrozenList())
    if not found.is_file():
        return FrozenList()
    try:
        return FrozenList(decode_json(logged_text(str(found)), Sequence[str]))
    except DecodeError:
        return None


def mutants_run(
    context: Context, options: Sequence[str], excluded: Sequence[str]
) -> Verdict:
    log = log_of(context, "mutation")
    output = Path(tempfile.mkdtemp(prefix="mutation.", dir=context.logs))
    environ = environment(**{PROPTEST: "32"})
    status = appended(
        (
            *cargo_of(context),
            "mutants",
            *options,
            "--output",
            output.as_posix(),
        ),
        context.project,
        log,
        environ,
    )
    if status == NOT_STARTED:
        return unstarted(log)
    eligible = output / "eligible.json"
    report = output / "mutants.out"
    if (
        status not in MUTATED
        or captured(
            (
                *cargo_of(context),
                "mutants",
                "--workspace",
                "--no-config",
                "--list",
                "--json",
            ),
            context.project,
            str(eligible),
            log,
            environ,
        )
        or not (report / "mutants.json").is_file()
    ):
        return Verdict("failed")
    return ruled(
        context,
        "mutation",
        (mutation_request, mutation_run),
        (
            (report / "mutants.json").as_posix(),
            (report / "outcomes.json").as_posix(),
            f"--eligible={eligible.as_posix()}",
            *excluded,
        ),
        Inputs(cwd=context.project),
    )


def mutated(context: Context, _: Sequence[str]) -> Verdict:
    missing = uninstalled(MUTANTS)
    if missing is not None:
        return missing
    excluded = shell_exclusions(context)
    if excluded is None:
        return UNREAD_SHELL
    try:
        options = mutation_options(context)
    except DecodeError as error:
        return undecoded(context, "mutation", error)
    tester = present(f"cargo-{NEXTEST}", inherited())
    return mutants_run(
        context,
        (
            *options,
            *(("--test-tool", NEXTEST) if tester else ()),
            *(word for path in excluded for word in ("--exclude", path)),
        ),
        excluded,
    )


def unused_dependencies(context: Context, _: Sequence[str]) -> Verdict:
    missing = uninstalled(MACHETE)
    if missing is not None:
        return missing
    log = log_of(context, "unused-dependencies")
    status = appended(
        (*cargo_of(context), "machete"), context.project, log, inherited()
    )
    if status == NOT_STARTED:
        return unstarted(log)
    return Verdict("passed" if status == 0 else "failed")


def releases(context: Context) -> FrozenList[Unit]:
    return FrozenList((
        Unit(
            "mutation",
            "release",
            "project",
            mutated,
            tools=FrozenList(("CARGO_MUTANTS",)),
        ),
        Unit(
            "unused-dependencies",
            "release",
            "project",
            unused_dependencies,
            tools=FrozenList(("CARGO_MACHETE",)),
        ),
        duplication(context, "rust"),
        volume("rs"),
    ))


def libraries_units(layered: Layers | Verdict) -> FrozenList[Unit]:
    if isinstance(layered, Verdict):
        return FrozenList(
            Unit(check, "commit", "packages", layered)
            for check in ("core", "api")
        )
    if layered.problem is not None:
        return FrozenList((
            Unit(
                "core", "commit", "packages", Verdict("failed", layered.problem)
            ),
            Unit("api", "commit", "packages", UNDESCRIBED),
        ))
    if not layered.libraries:
        return FrozenList((
            Unit("core", "commit", "packages", NO_LIBRARIES),
            Unit("api", "commit", "packages", NO_LIBRARIES),
        ))
    return FrozenList(
        Unit(
            check,
            "commit",
            "packages",
            partial(step, layered.libraries),
            packages=layered.libraries,
        )
        for check, step in (("core", cored), ("api", apis))
    )


def declared(context: Context) -> FrozenList[Unit]:
    return FrozenList((
        exceptions("rust"),
        workflow(context),
        docs("doc-links", context),
        docs("glossary", context),
        mode(context),
        Unit(
            "format",
            "commit",
            "project",
            formatting(context),
            inputs=suite_scoped_inputs,
        ),
        Unit("lint", "commit", "packages", linted),
        *libraries_units(layers(context)),
        Unit(
            "shell",
            "commit",
            "packages",
            shell,
            tools=FrozenList(("RUST_DECISIONS",)),
        ),
        Unit(
            "shell-share",
            "commit",
            "project",
            shell_share,
            tools=FrozenList(("RUST_DECISIONS",)),
            inputs=suite_scoped_inputs,
        ),
        *tests(context),
        *releases(context),
    ))


@dataclass(frozen=True, slots=True)
class RustGate:
    language: Language = "rust"

    @staticmethod
    def toolchain(context: Context, /) -> str:
        return toolchain(context)

    @staticmethod
    def packages(context: Context, /) -> FrozenOrderedDict[str, str]:
        found = project_files(context)
        if found is None:
            return FrozenOrderedDict()
        return FrozenOrderedDict(found.packages)

    @staticmethod
    def generated(_: Context, /) -> str | None:
        return ""

    @staticmethod
    def units(context: Context, /) -> FrozenList[Unit]:
        return declared(context)


GATE = RustGate()
