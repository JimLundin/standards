import json
import os
import tempfile
from dataclasses import dataclass, field
from functools import partial
from itertools import starmap
from pathlib import Path
lazy from collections.abc import Callable, Container, Mapping, Sequence

from checks.base.exceptions import EXCEPTIONS, FLAKY, Exceptions, named
from checks.base.git_index import File, listed, project
from checks.base.schema import InvalidInputError, Records, valid
from checks.base.values import Finding, Outcome, Verdict, required
from checks.gates.shared import (
    MEASURED,
    SCC,
    Scan,
    Standard,
    began,
    cached,
    docs,
    drifted,
    duplication,
    exceptions,
    exceptions_at,
    files,
    logged_text,
    mode,
    moved,
    parts,
    read,
    ruled,
    sha256,
    slop_scan,
    stamp,
    stopping,
    texts,
    unchanged,
    undecoded,
    volume,
    workflow,
    written_in,
)
from checks.plan import units, verdicts
from checks.plan.declaration import Command, Unit
from checks.plan.suites import SUITES, SuiteDocument, load, owned_by_suites
from checks.plan.tools import PLACEHOLDER, Tool
from checks.plan.verdicts import (
    FAILED,
    NOT_STARTED,
    StoppedError,
    ensured,
    exited,
    settled,
    started,
    succeeded,
)
from checks.rules.repository.shell import exclusions
from checks.runtime import schemas
from checks.runtime.cache import cache_root
from checks.runtime.decoder import decode_json, decode_toml, optional
from checks.runtime.markup import decode_xml
from checks.runtime.package import Package, Readers
from checks.runtime.process import (
    appended,
    captured,
    inherited,
    present,
    printed,
    run,
)
from checks.runtime.runner import log_of
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet
lazy from checks.base.markup import XmlElement
lazy from checks.base.schema import Wanted
lazy from checks.gates.shared import Trees
lazy from checks.plan.declaration import Context, Step
lazy from checks.plan.results import Tier
lazy from checks.plan.suites import Suites
lazy from checks.runtime.schemas import Kinds

from standards_rust.gates.rust_cache import COMMANDS
from standards_rust.rules import (
    cargo_commands,
    rust_api,
    rust_core,
    rust_layers,
    scip,
    unused_public,
)
from standards_rust.rules import shell as rust_shell
from standards_rust.rules.attribution import (
    Evidence,
    analysis_findings,
    passed,
    unfinished,
)
from standards_rust.rules.cargo import (
    ARTIFACT,
    CARGO_RECORD,
    COMPILER_MESSAGE,
    Artifact,
    CargoRecord,
    CompilerMessage,
    MetadataPayload,
    cargo_wanted,
    owned,
    package_roots,
    unpublished_libraries,
    workspace,
)
from standards_rust.rules.cargo import metadata_of as cargo_metadata
from standards_rust.rules.cargo_commands import (
    MUTATED,
    NEXTEST,
    PROPTEST,
    library_file,
    mutants_flags,
    sources_below,
    wraps_sccache,
)
from standards_rust.rules.catalog import UNUSED_PUBLIC
from standards_rust.rules.clippy import (
    CLIPPY,
    ClippyPayload,
    clippy_config,
    rendered,
)
from standards_rust.rules.drift import (
    CLIPPY_STANDARD,
    CONFIG,
    MEASURE,
    RUST,
    rust_drift,
    rust_sources,
    rust_wanted,
)
from standards_rust.rules.inputs import Reads, suite_files
from standards_rust.rules.policy import suppressions
from standards_rust.rules.public_items import (
    PUBLIC_DOCUMENT,
    PublicDocument,
    public_wanted,
    read_public,
)
from standards_rust.rules.rust_config import (
    CARGO_CONFIG,
    CARGO_MANIFEST,
    MUTANTS_CONFIG,
    NEXTEST_CONFIG,
    CargoConfig,
    CargoLints,
    CargoManifest,
    MutantsConfig,
    NextestConfig,
    nextest_config,
)
from standards_rust.rules.rust_test_evidence import (
    Mutant,
    MutantsRun,
    MutationReport,
    NextestList,
    flaky_run,
    mutation_run,
)
from standards_rust.rules.rustdoc import (
    BOUND_PAYLOAD,
    OBJECT_PAYLOAD,
    RUSTDOC_ENVELOPE,
    RUSTDOC_PAYLOAD,
    BoundPayload,
    ObjectPayload,
    RustdocEnvelope,
    RustdocPayload,
)
from standards_rust.rules.shell import DECISION_RECORD, DecisionRecord
from standards_rust.rules.sources import parse
from standards_rust.rules.tool_output import (
    clippy_findings,
    compiler_messages,
    rendered_messages,
)
from standards_rust.rules.verdicts import (
    libraries_of,
    library_verdicts,
    nextest_verdict,
)
lazy from standards_rust.rules.cargo import CargoMetadata
lazy from standards_rust.rules.cargo import Package as CargoPackage
lazy from standards_rust.rules.rust_layers import Layers

KINDS: Kinds = schemas.KINDS | FrozenOrderedDict((
    schemas.declared(ARTIFACT, Artifact),
    schemas.declared(BOUND_PAYLOAD, BoundPayload),
    schemas.declared(CARGO_CONFIG, CargoConfig),
    schemas.declared(CARGO_MANIFEST, CargoManifest),
    schemas.declared(CARGO_RECORD, CargoRecord),
    schemas.declared(CLIPPY, ClippyPayload),
    schemas.declared(COMPILER_MESSAGE, CompilerMessage),
    schemas.declared(DECISION_RECORD, DecisionRecord),
    schemas.declared(MUTANTS_CONFIG, MutantsConfig),
    schemas.declared(NEXTEST_CONFIG, NextestConfig),
    schemas.declared(OBJECT_PAYLOAD, ObjectPayload),
    schemas.declared(PUBLIC_DOCUMENT, PublicDocument),
    schemas.declared(RUSTDOC_ENVELOPE, RustdocEnvelope),
    schemas.declared(RUSTDOC_PAYLOAD, RustdocPayload),
))
STANDARD_POLICY = Standard(
    RUST, rust_drift, rust_wanted, Readers(parse, rust_sources, suppressions)
)


def known(wanted: Sequence[Wanted]) -> Records:
    return schemas.known(KINDS, wanted)


def staged(want: Callable[[Records], Sequence[Wanted]]) -> Records:
    return schemas.staged(KINDS, want)


MANIFEST = "Cargo.toml"
METADATA = "metadata.json"
CORE_TARGET = "wasm32v1-none"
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
NO_CARGO = Verdict("skipped", "cargo not installed", "install cargo")
INDEX = "index.scip"
INDEX_SETTINGS = '{"cfg": {"setTest": false}}\n'
DECIDER = "rust-decisions"
DECISIONS = "decisions.jsonl"
SHELL_FILES = "shell-files.json"
PENDING = "shell-files-pending.json"
FLAKY_RUNS = FrozenOrderedSet(("flakyFailure", "flakyError"))
TEST_OUTCOMES = FrozenOrderedDict({
    "failure": "nextest:failure",
    "error": "nextest:error",
    **dict.fromkeys(FLAKY_RUNS, "nextest:flaky"),
})
MUTANTS = "cargo-mutants"
MACHETE = "cargo-machete"
TESTER = f"cargo-{NEXTEST}"
UNREAD_SHELL = Verdict("failed", "could not read the shell files")
PASSED = Verdict("passed")
SLOP_CONFIG = f"{CONFIG}/slop/sgconfig.yml"


@dataclass(frozen=True, slots=True)
class TestRun:
    findings: FrozenList[Finding] = field(default_factory=FrozenList)
    flaky: bool = False


def read_metadata(source: str | None) -> CargoMetadata:
    return cargo_metadata(optional(decode_json, source, MetadataPayload))


def program_of(tool: Tool) -> str:
    first, *rest = tool.version
    return "-".join((first, *rest[:1])) if first == "cargo" else first


def install_fix(
    program: str, tools: Sequence[Tool], pins: Mapping[str, str]
) -> str:
    found = next(
        (
            tool
            for tool in tools
            if program_of(tool) == program and tool.pin in pins
        ),
        None,
    )
    if found is None:
        return f"install {program}"
    return (
        f"run {found.install.replace(PLACEHOLDER, required(pins, found.pin))}"
    )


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
            f"cargo install --locked --path {standards}/{MEASURE}",
        ),
        cargo("CARGO_MUTANTS", "mutants", "release"),
        cargo("CARGO_MACHETE", "machete", "release"),
        SCC,
    ))


def existing(context: Context, names: Sequence[str]) -> str | None:
    return next(
        (name for name in names if Path(context.project, name).exists()), None
    )


def uninstalled(context: Context, program: str) -> Verdict:
    fix = install_fix(program, tools(context.standards), context.pins)
    return Verdict("skipped", f"{program} not installed", fix)


def installed(context: Context, *programs: str) -> None:
    environ = inherited()
    absent = (
        program
        for program in ("cargo", *programs)
        if not present(program, environ)
    )
    _ = settled(
        next((uninstalled(context, program) for program in absent), None)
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
    if not (wraps_sccache(current) and present("sccache", current)):
        return current | extra
    _ = run("sccache", "--start-server")
    return current | {"RUSTC_WRAPPER": "sccache"} | extra


def metadata_path(context: Context) -> str:
    return Path(context.logs, METADATA).as_posix()


def metadata_of(context: Context) -> CargoMetadata:
    return read_metadata(logged_text(metadata_path(context)) or None)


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


@stopping
def layers(context: Context) -> Layers:
    installed(context)
    return rust_layers.layered(
        optional(decode_json, described(context), MetadataPayload)
    )


RUST_INPUTS = FrozenList((
    "**/*.rs",
    "**/Cargo.toml",
    "**/Cargo.lock",
    "**/rust-toolchain",
    "**/rust-toolchain.toml",
    "**/rustfmt.toml",
    "**/.rustfmt.toml",
    "**/clippy.toml",
    "**/.clippy.toml",
    "**/.cargo/**",
    "**/.config/nextest.toml",
    "**/.gitignore",
    "**/.gitattributes",
    EXCEPTIONS,
    SUITES,
))


@dataclass(frozen=True, slots=True)
class ProjectFiles:
    rust_inputs: Sequence[File]
    shared: Sequence[str]
    packages: Mapping[str, str]


def package_inputs(
    files: Sequence[File],
    packages: Sequence[CargoPackage],
    suite_owned: Container[str],
) -> FrozenOrderedDict[str, str]:
    return units.package_inputs(
        files,
        FrozenOrderedDict(
            (file.path, owned(file.path, packages)) for file in files
        ),
        FrozenOrderedDict(
            (package.name, package.dependencies) for package in packages
        ),
        suite_owned,
    )


def workspace_files(
    files: Sequence[File],
    metadata: CargoMetadata,
    packages: Sequence[CargoPackage],
    loaded: Suites,
    exceptions: Exceptions,
) -> ProjectFiles:
    shared = FrozenList(entry.path for entry in named(exceptions.entries))
    exclusive = suite_files(
        files,
        metadata,
        packages,
        owned_by_suites(loaded),
        Reads(RUST_INPUTS, units.READ_BY_NO_CHECK, shared),
    )
    return ProjectFiles(
        FrozenList(
            file
            for file in files
            if file.path not in exclusive or owned(file.path, packages)
        ),
        shared,
        package_inputs(files, packages, exclusive),
    )


def project_files(context: Context) -> ProjectFiles | None:
    taken = context.snapshot
    if taken is None:
        return None
    try:
        metadata = read_metadata(described(context))
        excepted = exceptions_at(context.project)
        packages = workspace(metadata)
        loaded = load(
            optional(decode_toml, read(context.project, SUITES), SuiteDocument),
            "rust",
            FrozenList(package.name for package in packages),
            FrozenList(context.pins),
        )
    except InvalidInputError:
        return None
    return workspace_files(
        files(project(taken)), metadata, packages, loaded, excepted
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
            Path(context.standards, CONFIG, "rustfmt.toml").as_posix(),
        )
    )
    return Command(FrozenList((*cargo_of(context), "fmt", "--check", *options)))


def declares_lints(context: Context) -> bool:
    try:
        manifest = valid(
            decode_toml(read(context.project, MANIFEST) or "", CargoManifest)
        )
    except InvalidInputError:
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
        Path(context.standards, CONFIG).as_posix(), "Cargo.fragment.toml"
    )
    manifest = valid(decode_toml(fragment or "", CargoManifest))
    return fragment_lints(manifest.get("lints", CargoLints()))


def text_at(path: Path) -> str:
    return read(path.parent.as_posix(), path.name) or ""


def rewritten(target: Path, data: bytes) -> None:
    if target.is_file() and target.read_bytes() == data:
        return
    handle, work = tempfile.mkstemp(
        dir=target.parent, prefix=".", suffix=".toml"
    )
    with os.fdopen(handle, "wb") as written:
        _ = written.write(data)
    _ = Path(work).replace(target)


def configured(context: Context, layer: str, folder: Path) -> None:
    standard = Path(context.standards, CLIPPY_STANDARD)
    own = existing(context, CLIPPY_CONFIGS)
    base = Path(context.project, own) if own else standard
    config = rendered(
        clippy_config(decode_toml(text_at(base), ClippyPayload)),
        clippy_config(decode_toml(text_at(standard), ClippyPayload)),
        core=layer == "core",
    )
    folder.mkdir(parents=True, exist_ok=True)
    rewritten(folder / "clippy.toml", config.encode())


def cargo_known(text: str | None) -> Records:
    return staged(partial(cargo_wanted, text or ""))


def junit_report(context: Context, check: str) -> XmlElement | None:
    junit = Path(context.logs, f"{check}.junit.xml")
    if not junit.is_file():
        return None
    try:
        return decode_xml(logged_text(str(junit)))
    except InvalidInputError:
        return None


def credited(
    context: Context,
    check: str,
    selected: Sequence[str],
    checked: Verdict | None = None,
    undocumented: Sequence[str] = (),
) -> FrozenList[str]:
    try:
        metadata = metadata_of(context)
    except InvalidInputError:
        return FrozenList()
    built = logged_text(str(Path(context.logs, f"{check}.jsonl")))
    evidence = Evidence(
        built,
        cargo_known(built),
        analysis_findings(checked),
        junit_report(context, check),
        FrozenList(undocumented),
    )
    return passed(check, "1", evidence, selected, metadata)


@stopping
def linted(context: Context, selected: Sequence[str]) -> Verdict:
    folder = Path(context.logs, "lint")
    report = Path(context.logs, "lint.jsonl")
    try:
        flags = lints(context)
        configured(context, "lint", folder)
    except InvalidInputError as error:
        return undecoded(context, "lint", error)
    status = started(
        captured(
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
        ),
        NO_CARGO,
    )
    try:
        emitted = logged_text(str(report))
        messages = compiler_messages(emitted, cargo_known(emitted))
    except InvalidInputError as error:
        return undecoded(context, "lint", error)
    with Path(log_of(context, "lint")).open("ab") as log:
        _ = log.write(rendered_messages(messages).encode())
    found = clippy_findings(Path(context.project).as_posix(), messages)
    return outcome_of(
        context,
        "lint",
        Verdict("passed", findings=found),
        selected,
        completed=status == 0,
    )


def batch_failed(
    context: Context,
    check: str,
    checked: Verdict,
    selected: Sequence[str],
    undocumented: Sequence[str] = (),
) -> Verdict:
    return Verdict(
        "failed",
        findings=checked.findings,
        passed=credited(context, check, selected, checked, undocumented),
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
    return batch_failed(context, check, checked, selected)


def targeted(log: str, status: int) -> None:
    fix = f"rustup target add {CORE_TARGET}"
    if status and UNINSTALLED in logged_text(log):
        with Path(log).open("ab") as written:
            _ = written.write(f"{fix}\n".encode())
        missing = f"the {CORE_TARGET} target {UNINSTALLED}"
        raise StoppedError(Verdict("failed", missing, fix))


@stopping
def cored(
    libraries: Sequence[str], context: Context, selected: Sequence[str]
) -> Verdict:
    checkout = sha256(Path(context.project).resolve().as_posix().encode())
    folder = cache_root() / "clippy" / checkout / "core"
    try:
        configured(context, "core", folder)
    except InvalidInputError as error:
        return undecoded(context, "core", error)
    log = log_of(context, "core")
    messages = Path(context.logs, "core.jsonl")
    status = started(
        captured(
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
        ),
        NO_CARGO,
    )
    targeted(log, status)
    tracked = listed(context.snapshot, ("*",))
    checked = ruled(
        context,
        "core",
        partial(core_outcome, context, messages, tracked, completed=not status),
    )
    return outcome_of(context, "core", checked, selected, completed=not status)


def core_outcome(
    context: Context, messages: Path, tracked: Sequence[str], *, completed: bool
) -> Outcome:
    root = context.project
    metadata = read_metadata(read(root, metadata_path(context)))
    diagnostics = read(root, messages.as_posix())
    ran = rust_core.CoreRun(
        metadata, diagnostics, completed, cargo_known(diagnostics)
    )
    sources = texts(root, rust_core.sources_of(metadata, tracked))
    return rust_core.run(ran, tracked, sources, exceptions_at(root))


def api_of(
    context: Context, built: Sequence[str], *, completed: bool
) -> Outcome:
    root = context.project
    metadata = read_metadata(read(root, metadata_path(context)))
    documents = rust_api.documents(metadata, built)
    found = texts(root, documents)
    sources = FrozenList(found.get(document) for document in documents)
    return rust_api.run(
        sources,
        exceptions_at(root),
        staged(partial(rust_api.wanted, sources)),
        completed=completed,
    )


def documented(
    context: Context,
    environ: FrozenOrderedDict[str, str],
    library: str,
    check: str = "api",
) -> int:
    log = log_of(context, check)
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
        context, "api", partial(api_of, context, built, completed=completed)
    )
    return api_outcome(context, checked, selected, unfinished(statuses))


def api_outcome(
    context: Context,
    checked: Verdict,
    selected: Sequence[str],
    undocumented: Sequence[str],
) -> Verdict:
    if not undocumented and checked.status == "passed":
        return checked
    return batch_failed(context, "api", checked, selected, undocumented)


def remeasured(context: Context, since: Trees | None) -> int:
    records = Path(context.logs, DECISIONS)
    stamped = Path(context.logs, f"{DECISIONS}.status")
    kept = cached(stamped, since)
    if kept is not None:
        return kept
    metadata = metadata_of(context)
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


def shell_measured(context: Context) -> rust_shell.Measured:
    root = context.project
    measures = read(root, Path(context.logs, DECISIONS).as_posix())
    return rust_shell.Measured(
        optional(
            decode_json, read(root, metadata_path(context)), MetadataPayload
        ),
        measures,
        known(rust_shell.wanted(measures)),
    )


@stopping
def decided(
    context: Context, check: str, rule: Callable[[], Outcome]
) -> Verdict:
    since = began(context)
    unchanged(context, check, drift=drifted(context, since))
    try:
        status = measure(context, check, since)
    except InvalidInputError as error:
        return undecoded(context, check, error)
    succeeded(status, FAILED)
    checked = ruled(context, check, rule)
    unchanged(context, check, drift=moved(context, since))
    return checked


@stopping
def shell(context: Context, selected: Sequence[str]) -> Verdict:
    installed(context, DECIDER)
    pending = Path(context.logs, PENDING)
    pending.unlink(missing_ok=True)
    checked = decided(
        context,
        "shell",
        lambda: rust_shell.run(
            shell_measured(context),
            exceptions_at(context.project),
            pending.as_posix(),
        ),
    )
    if checked == MEASURED:
        return checked
    if pending.is_file():
        _ = pending.replace(Path(context.logs, SHELL_FILES))
    return outcome_of(context, "shell", checked, selected, completed=True)


@stopping
def shell_share(context: Context, _: Sequence[str]) -> Verdict:
    installed(context, DECIDER)
    return decided(
        context,
        "shell-share",
        lambda: rust_shell.share_run(
            shell_measured(context), exceptions_at(context.project)
        ),
    )


def proptest_cases(
    context: Context, *, release: bool
) -> FrozenOrderedDict[str, str]:
    config = Path(context.project, ".cargo", "config.toml")
    return cargo_commands.proptest_cases(
        config.read_bytes() if config.is_file() else b"", release=release
    )


def nextest_settings(context: Context, junit: Path) -> Path:
    overrides = nextest_config(exceptions_at(context.project))
    config = Path(context.logs, "nextest.toml")
    _ = config.write_bytes(
        "".join(
            f"{line}\n"
            for line in (
                *overrides,
                "[profile.default.junit]",
                f"path = {json.dumps(junit.as_posix())}",
            )
        ).encode()
    )
    return config


def first_outcome(case: XmlElement) -> XmlElement | None:
    return next(
        (child for child in case.children if child.tag in TEST_OUTCOMES), None
    )


def test_finding(binary: str, case: XmlElement, outcome: XmlElement) -> Finding:
    name = case.attribute("name")
    message = outcome.attributes.get(
        "message", outcome.attributes.get("type", "")
    )
    return Finding(
        required(TEST_OUTCOMES, outcome.tag), f"{binary} {name}: {message}"
    )


def test_run(text: str) -> TestRun:
    outcomes = FrozenList(
        (suite.attribute("name"), case, outcome)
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
) -> Verdict:
    junit = Path(context.logs, f"{check}.junit.xml")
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
    return ruled(context, check, partial(flaked, context, junit, reports))


def flaky_checked(
    context: Context, check: str, config: Path, globs: Sequence[str]
) -> Verdict:
    return listed_flaky(context, check, config, globs) if globs else PASSED


def flaked(
    context: Context, junit: Path, reports: Sequence[tuple[str, Path]]
) -> Outcome:
    root = context.project
    listings = FrozenOrderedDict(
        (glob, decode_json(read(root, report.as_posix()) or "", NextestList))
        for glob, report in reports
    )
    return flaky_run(
        decode_xml(read(root, junit.as_posix()) or ""),
        listings,
        exceptions_at(root),
    )


def junit_run(context: Context, check: str, junit: Path) -> TestRun | Verdict:
    try:
        return (
            test_run(logged_text(str(junit))) if junit.is_file() else TestRun()
        )
    except InvalidInputError as error:
        return undecoded(context, check, error)


def unpassed(
    context: Context,
    check: str,
    selected: Sequence[str],
    run: TestRun,
    status: int,
) -> None:
    if status:
        raise StoppedError(
            Verdict(
                "failed",
                findings=run.findings,
                passed=credited(context, check, selected),
            )
        )


@stopping
def nextested(
    check: str, context: Context, selected: Sequence[str], *, release: bool
) -> Verdict:
    installed(context, TESTER)
    junit = Path(context.logs, f"{check}.junit.xml")
    junit.unlink(missing_ok=True)
    try:
        globs = FrozenList(
            dict.fromkeys(exceptions_at(context.project).paths(FLAKY))
        )
        config = nextest_settings(context, junit)
    except InvalidInputError as error:
        return undecoded(context, check, error)
    status = started(
        appended(
            cargo_commands.nextest_argv(
                cargo_of(context), selected, config.as_posix(), release=release
            ),
            context.project,
            log_of(context, check),
            environment(**proptest_cases(context, release=release)),
        ),
        NO_CARGO,
    )
    run = settled(junit_run(context, check, junit))
    unpassed(context, check, selected, run, status)
    stale = flaky_checked(context, check, config, globs)
    return nextest_verdict(run.findings, stale, retried=run.flaky)


@stopping
def doctested(context: Context, _: Sequence[str]) -> Verdict:
    status = appended(
        (*cargo_of(context), "test", "--doc", "--quiet"),
        context.project,
        log_of(context, "doctest"),
        environment(**proptest_cases(context, release=True)),
    )
    return exited(status, NO_CARGO)


def runner_version(context: Context) -> str:
    return f"{NEXTEST} {required(context.pins, 'NEXTEST')}"


def children_of(folder: Path) -> FrozenList[Path]:
    try:
        return FrozenList(folder.iterdir())
    except OSError:
        return FrozenList()


def subfolders(child: Path) -> FrozenList[Path]:
    return FrozenList() if child.is_symlink() else children_of(child)


def holds_library(child: Path, *, sourced: bool) -> bool:
    inner = sources_below(child.name, sourced=sourced)
    return library_file(child.name, sourced=sourced) or any(
        holds_library(found, sourced=inner) for found in subfolders(child)
    )


def has_library(context: Context) -> bool:
    return any(
        holds_library(child, sourced=False)
        for child in children_of(Path(context.project))
        if child.name != "target"
    )


def tests(context: Context) -> FrozenList[Unit]:
    return FrozenList((
        Unit(
            "test",
            "step",
            "packages",
            partial(nextested, "test", release=False),
            last="step",
            version=runner_version,
        ),
        Unit(
            "test-release",
            "release",
            "packages",
            partial(nextested, "test-release", release=True),
            version=runner_version,
        ),
        *doctests(context),
    ))


def doctests(context: Context) -> FrozenList[Unit]:
    return FrozenList(
        (Unit("doctest", "release", "project", doctested),)
        if has_library(context)
        else ()
    )


def unstarted(log: str) -> Verdict:
    *_, error = ("", *logged_text(log).splitlines())
    return Verdict("failed", error or None)


def ran(status: int, log: str) -> int:
    if status == NOT_STARTED:
        raise StoppedError(unstarted(log))
    return status


def mutation_options(context: Context) -> FrozenList[str]:
    if Path(context.project, ".cargo", "mutants.toml").exists():
        return FrozenList()
    return cargo_commands.mutation_options(
        Path(context.standards, CONFIG, "mutants.toml").as_posix(),
        read(context.project, MANIFEST),
    )


def shell_files(context: Context) -> Path:
    found = Path(context.logs, SHELL_FILES)
    if not found.is_file() and present(DECIDER, inherited()):
        _ = shell(context, FrozenList())
    return found


def shell_exclusions(context: Context) -> FrozenList[str] | None:
    found = shell_files(context)
    return exclusions(
        optional(
            decode_json,
            logged_text(str(found)) if found.is_file() else None,
            Sequence[str],
        )
    )


def mutation_outcome(
    context: Context, report: Path, eligible: Path, excluded: Sequence[str]
) -> Outcome:
    root = context.project
    return mutation_run(
        MutantsRun(
            decode_json(
                read(root, (report / "mutants.json").as_posix()) or "",
                Sequence[Mutant],
            ),
            optional(
                decode_json,
                read(root, (report / "outcomes.json").as_posix()),
                MutationReport,
            ),
            optional(
                decode_json, read(root, eligible.as_posix()), Sequence[Mutant]
            ),
        ),
        excluded,
        exceptions_at(root),
    )


@stopping
def mutants_run(
    context: Context,
    options: Sequence[str],
    excluded: Sequence[str],
    selected: Sequence[str],
) -> Verdict:
    log = log_of(context, "mutation")
    output = Path(tempfile.mkdtemp(prefix="mutation.", dir=context.logs))
    environ = environment(**{PROPTEST: "32"})
    status = ran(
        appended(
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
        ),
        log,
    )
    eligible = output / "eligible.json"
    report = output / "mutants.out"
    ensured(FAILED, condition=status in MUTATED)
    succeeded(
        captured(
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
        ),
        FAILED,
    )
    ensured(FAILED, condition=(report / "mutants.json").is_file())
    checked = ruled(
        context,
        "mutation",
        partial(mutation_outcome, context, report, eligible, excluded),
    )
    return outcome_of(context, "mutation", checked, selected, completed=True)


@stopping
def mutated(context: Context, selected: Sequence[str]) -> Verdict:
    installed(context, MUTANTS, TESTER)
    excluded = verdicts.present(shell_exclusions(context), UNREAD_SHELL)
    try:
        options = mutation_options(context)
    except InvalidInputError as error:
        return undecoded(context, "mutation", error)
    return mutants_run(
        context, mutants_flags(options, excluded, selected), excluded, selected
    )


@stopping
def unused_dependencies(context: Context, _: Sequence[str]) -> Verdict:
    installed(context, MACHETE)
    log = log_of(context, "unused-dependencies")
    status = ran(
        appended(
            (*cargo_of(context), "machete"), context.project, log, inherited()
        ),
        log,
    )
    return Verdict("passed" if status == 0 else "failed")


def releases(context: Context) -> FrozenList[Unit]:
    return FrozenList((
        Unit(
            "mutation",
            "release",
            "packages",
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
        Unit(UNUSED_PUBLIC, "release", "project", unused_public_items),
        duplication(context, "rust"),
        volume("rs"),
    ))


def analyzer_of(context: Context) -> FrozenList[str]:
    return FrozenList(
        word.replace("cargo", "rust-analyzer") for word in cargo_of(context)
    )


def indexed(context: Context, libraries: Sequence[str]) -> int:
    if not libraries:
        return 0
    settings = Path(context.logs, "rust-analyzer.json")
    _ = settings.write_text(INDEX_SETTINGS, encoding="utf-8")
    return appended(
        (
            *analyzer_of(context),
            "scip",
            ".",
            "--config-path",
            settings.as_posix(),
            "--output",
            Path(context.logs, INDEX).as_posix(),
        ),
        context.project,
        log_of(context, UNUSED_PUBLIC),
        environment(),
    )


def public_documents(
    context: Context, libraries: Sequence[str]
) -> FrozenOrderedDict[str, int]:
    environ = environment()
    return FrozenOrderedDict(
        (library, documented(context, environ, library, UNUSED_PUBLIC))
        for library in libraries
    )


def public_of(
    context: Context,
    metadata: CargoMetadata,
    built: Sequence[str],
    *,
    completed: bool,
) -> Outcome:
    root = context.project
    documents = FrozenOrderedDict(
        (name, next(iter(rust_api.documents(metadata, (name,))), None))
        for name in built
    )
    found = texts(
        root, (document for document in documents.values() if document)
    )
    sources = FrozenOrderedDict(
        (name, found.get(document) if document else None)
        for name, document in documents.items()
    )
    records = staged(partial(public_wanted, FrozenList(sources.values())))
    index = scip.index(Path(context.logs, INDEX).read_bytes())
    roots = package_roots(metadata)
    return unused_public.run(
        unused_public.workspace(
            index, roots, texts(root, (document.path for document in index))
        ),
        FrozenList(
            unused_public.Library(
                name, roots.get(name, ""), read_public(source, records)
            )
            for name, source in sources.items()
        ),
        exceptions_at(root),
        completed=completed,
    )


@stopping
def unused_public_items(context: Context, _: Sequence[str]) -> Verdict:
    installed(context)
    metadata = read_metadata(described(context))
    libraries = unpublished_libraries(metadata)
    statuses = public_documents(context, libraries)
    log = log_of(context, UNUSED_PUBLIC)
    stopped = unused_public.stopped(
        statuses, indexed(context, libraries), logged_text(log)
    )
    if stopped is not None:
        return stopped
    built = FrozenList(name for name, code in statuses.items() if not code)
    checked = ruled(
        context,
        UNUSED_PUBLIC,
        partial(
            public_of,
            context,
            metadata,
            built,
            completed=len(built) == len(libraries),
        ),
    )
    return unused_public.settled(checked, statuses)


def libraries_units(layered: Layers | Verdict) -> FrozenList[Unit]:
    libraries = libraries_of(layered)
    steps: FrozenOrderedDict[str, Step | Verdict] = FrozenOrderedDict({
        "core": partial(cored, libraries),
        "api": partial(apis, libraries),
    })
    return FrozenList(
        Unit(check, "commit", "packages", run, packages=libraries)
        for check, run in (steps | library_verdicts(layered)).items()
    )


def slop_scans(context: Context) -> FrozenList[Scan]:
    return FrozenList((
        Scan(
            Path(context.standards, SLOP_CONFIG).as_posix(),
            written_in(context, "rust"),
        ),
    ))


def declared(context: Context) -> FrozenList[Unit]:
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
        slop_scan(slop_scans),
        *tests(context),
        *releases(context),
    ))


@dataclass(frozen=True, slots=True)
class RustPlanning:
    @staticmethod
    def tools(standards: str, /) -> FrozenList[Tool]:
        return tools(standards)


@dataclass(frozen=True, slots=True)
class RustShell:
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
    def unready(_: str, _pins: Mapping[str, str], /) -> None:
        return None


@dataclass(frozen=True, slots=True)
class RustGate:
    @staticmethod
    def units(context: Context, /) -> FrozenList[Unit]:
        return declared(context)


LANGUAGE = Package(
    "rust",
    RustPlanning(),
    RustShell(),
    RustGate(),
    suite_packages=True,
    commands=COMMANDS,
)
