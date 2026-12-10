from functools import partial
from json import dumps
from os import fdopen
from pathlib import Path
from tempfile import mkdtemp, mkstemp
from typing import Final, Unpack, assert_never
lazy from collections.abc import Mapping, Sequence

from checks.base.exceptions import FLAKY
from checks.base.git_index import listed, project
from checks.base.pins import PinName
from checks.base.schema import EMPTY_MAPPING, Malformed, Records
from checks.base.sides import files_of
from checks.base.values import Failed, Outcome, Passed, Reason, Skipped, Verdict
from checks.gates.judging import exceptions_at, read, ruled, texts, undecoded
from checks.gates.shared import (
    SCC,
    ConfigReads,
    Scan,
    Standard,
    duplication,
    files,
    logged_text,
    policed,
    repository_units,
    scanned,
    sha256,
    volume,
    written_in,
)
from checks.plan.declaration import Command, Unit
from checks.plan.suites import SUITES, SuiteDocument, load
from checks.plan.tools import Tool
from checks.plan.units import project_inputs
from checks.plan.verdicts import FAILED, NOT_STARTED, exited
from checks.runtime import schemas
from checks.runtime.cache import cache_root
from checks.runtime.decoder import decode_json, decode_toml, optional
from checks.runtime.markup import decode_xml
from checks.runtime.package import Package, Readers
from checks.runtime.process import appended, captured, invoked
from checks.runtime.runner import log_of
from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
from standards_runtime.results import Err, Ok, Result, collected
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.markup import XmlElement
lazy from checks.base.schema import Wanted
lazy from checks.plan.declaration import Context, Selected, Step
lazy from checks.runtime.schemas import Kinds

from standards_rust.gates.manifests import described
from standards_rust.rules import (
    cargo_commands,
    rust_api,
    rust_core,
    rust_layers,
    scip,
    unused_public,
)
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
    cargo_wanted,
    package_roots,
    unpublished_libraries,
    workspace,
)
from standards_rust.rules.cargo import metadata_of as cargo_metadata
from standards_rust.rules.cargo_commands import (
    MUTATED,
    NEXTEST,
    PROPTEST,
    PROPTEST_CASES,
    install_fix,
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
    RUST,
    rust_drift,
    rust_sources,
    rust_wanted,
)
from standards_rust.rules.inputs import ProjectFiles, workspace_files
from standards_rust.rules.policy import suppressions
from standards_rust.rules.public_items import (
    PUBLIC_DOCUMENT,
    PublicDocument,
    PublicItem,
    UnreadDocument,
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
    NextestRun,
    flaky_run,
    mutation_run,
    nextest_run,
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
lazy from standards_rust.rules.rust_layers import Layers

KINDS: Final[Kinds] = schemas.KINDS | FrozenOrderedDict((
    schemas.declared(ARTIFACT, kind=Artifact),
    schemas.declared(BOUND_PAYLOAD, kind=BoundPayload),
    schemas.declared(CARGO_CONFIG, kind=CargoConfig),
    schemas.declared(CARGO_MANIFEST, kind=CargoManifest),
    schemas.declared(CARGO_RECORD, kind=CargoRecord),
    schemas.declared(CLIPPY, kind=ClippyPayload),
    schemas.declared(COMPILER_MESSAGE, kind=CompilerMessage),
    schemas.declared(MUTANTS_CONFIG, kind=MutantsConfig),
    schemas.declared(NEXTEST_CONFIG, kind=NextestConfig),
    schemas.declared(OBJECT_PAYLOAD, kind=ObjectPayload),
    schemas.declared(PUBLIC_DOCUMENT, kind=PublicDocument),
    schemas.declared(RUSTDOC_ENVELOPE, kind=RustdocEnvelope),
    schemas.declared(RUSTDOC_PAYLOAD, kind=RustdocPayload),
))
STANDARD_POLICY: Final = Standard(
    configuration=RUST,
    drift=rust_drift,
    wanted=rust_wanted,
    readers=Readers(
        parse=parse, findings=rust_sources, suppressions=suppressions
    ),
)

NO_EXTRA: Final = FrozenOrderedDict[str, str]()


def known(wanted: Sequence[Wanted]) -> Records:
    return schemas.known(KINDS, wanted=wanted)


def staged(want: schemas.Want) -> Records:
    return schemas.staged(KINDS, want=want)


MANIFEST: Final = "Cargo.toml"
CORE_TARGET: Final = "wasm32v1-none"
UNINSTALLED: Final = "may not be installed"
TOOLCHAINS: Final = FrozenList(("rust-toolchain", "rust-toolchain.toml"))
RUST_PIN: Final = "RUST"
COMPONENTS: Final = "clippy,rustfmt,rust-analyzer"
RUST_TOOLCHAIN: Final = Tool(
    pin=RUST_PIN,
    version=FrozenList((
        "rustup",
        "which",
        "--toolchain",
        "{}",
        "rust-analyzer",
    )),
    install=f"rustup toolchain install {{}} --component {COMPONENTS} --target {CORE_TARGET}",
)
CLIPPY_CONFIGS: Final = FrozenList(("clippy.toml", ".clippy.toml"))
RUSTFMT_CONFIGS: Final = FrozenList(("rustfmt.toml", ".rustfmt.toml"))
BANS: Final = FrozenList((
    "-D",
    "clippy::disallowed_types",
    "-D",
    "clippy::disallowed_methods",
    "-D",
    "clippy::disallowed_macros",
))
FLAGS: Final = FrozenOrderedDict({
    "allow": "-A",
    "warn": "-W",
    "deny": "-D",
    "forbid": "-F",
})
NO_CARGO: Final = Verdict(
    status=Skipped(
        reason=Reason(text="cargo not installed", fix="install cargo")
    )
)
INDEX: Final = "index.scip"
INDEX_SETTINGS: Final = '{"cfg": {"setTest": false}}\n'
MUTANTS: Final = "cargo-mutants"
MACHETE: Final = "cargo-machete"
TESTER: Final = f"cargo-{NEXTEST}"
PASSED: Final = Verdict(status=Passed())
RULES_CONFIG: Final = f"{CONFIG}/rules/sgconfig.yml"
RULES_CORE_CONFIG: Final = f"{CONFIG}/rules-core/sgconfig.yml"


def cargo(pin: PinName, *, command: str) -> Tool:
    return Tool(
        pin=pin,
        version=FrozenList(("cargo", command, "--version")),
        install=f"cargo install --locked cargo-{command}@{{}}",
    )


def rust_tools(project: str) -> FrozenList[Tool]:
    owned = any(Path(project, name).exists() for name in TOOLCHAINS)
    return FrozenList((
        *(() if owned else (RUST_TOOLCHAIN,)),
        cargo("NEXTEST", command="nextest"),
        Tool(
            pin="SCCACHE",
            version=FrozenList(("sccache", "--version")),
            install="cargo install --locked sccache@{}",
        ),
        cargo("CARGO_MUTANTS", command="mutants"),
        cargo("CARGO_MACHETE", command="machete"),
        SCC,
    ))


def tools(
    _standards: str, *, project: str
) -> Result[FrozenList[Tool], Malformed]:
    return Ok(value=rust_tools(project))


def existing(context: Context, *, names: Sequence[str]) -> str | None:
    return next(
        (name for name in names if Path(context.project, name).exists()), None
    )


def uninstalled(context: Context, *, program: str) -> Verdict:
    fix = install_fix(
        program, tools=rust_tools(context.project), pins=context.pins
    )
    return Verdict(
        status=Skipped(reason=Reason(text=f"{program} not installed", fix=fix))
    )


def installed(context: Context, *programs: str) -> Verdict | None:
    absent = (
        program
        for program in ("cargo", *programs)
        if context.tools.locate(program, environment=context.environment)
        is None
    )
    return next(
        (uninstalled(context, program=program) for program in absent), None
    )


def cargo_of(context: Context) -> FrozenList[str]:
    if existing(context, names=TOOLCHAINS):
        return FrozenList(("cargo",))
    return FrozenList(("cargo", f"+{context.pins.RUST}"))


def toolchain(context: Context) -> str:
    if existing(context, names=TOOLCHAINS):
        return ""
    return f"{RUST_PIN}={context.pins.RUST}"


def environment(
    context: Context, *, extra: Mapping[str, str] = NO_EXTRA
) -> FrozenOrderedDict[str, str]:
    current = context.environment
    if (
        not wraps_sccache(current)
        or context.tools.locate("sccache", environment=current) is None
    ):
        return FrozenOrderedDict(extra)
    _ = invoked(context, argv=("sccache", "--start-server"))
    return FrozenOrderedDict({"RUSTC_WRAPPER": "sccache", **extra})


def metadata_of(context: Context) -> Result[CargoMetadata, Malformed]:
    return cargo_metadata(
        described(context.project, environment=context.environment)
    )


def layers(context: Context) -> Layers:
    return rust_layers.layered(
        described(context.project, environment=context.environment)
    )


def project_files(context: Context) -> ProjectFiles | None:
    snapshot = context.snapshot
    if isinstance(snapshot, Err):
        return None
    taken = snapshot.value
    metadata = metadata_of(context)
    if isinstance(metadata, Err):
        return None
    packages = workspace(metadata.value)
    if isinstance(packages, Err):
        return None
    loaded = load(
        optional(
            decode_toml,
            text=read(context.project, path=SUITES),
            schema=SuiteDocument,
        ),
        language="rust",
        packages=FrozenList(package.name for package in packages.value),
    )
    return workspace_files(
        files(project(taken)),
        metadata=metadata.value,
        packages=packages.value,
        loaded=loaded,
        exceptions=exceptions_at(context.project),
    )


def suite_scoped_inputs(context: Context) -> str | None:
    found = project_files(context)
    return (
        project_inputs(found.rust_inputs, side=None, shared=found.shared)
        if found
        else None
    )


def rustfmt(context: Context, *, flags: Sequence[str] = ()) -> Command:
    options = (
        ()
        if existing(context, names=RUSTFMT_CONFIGS)
        else (
            "--",
            "--config-path",
            Path(context.standards, CONFIG, "rustfmt.toml").as_posix(),
        )
    )
    return Command(
        argv=FrozenList((*cargo_of(context), "fmt", *flags, *options))
    )


def declares_lints(context: Context) -> bool:
    manifest = decode_toml(
        read(context.project, path=MANIFEST) or "", schema=CargoManifest
    )
    if isinstance(manifest, Err):
        return False
    return "lints" in manifest.value or "lints" in manifest.value.get(
        "workspace", EMPTY_MAPPING
    )


def fragment_lints(lints: CargoLints) -> FrozenList[str]:
    sections = (
        ("", lints.get("rust", EMPTY_MAPPING)),
        ("clippy::", lints.get("clippy", EMPTY_MAPPING)),
    )
    settings = (
        (prefix, name, setting)
        for prefix, section in sections
        for name, setting in section.items()
    )
    return FrozenList(
        word
        for prefix, name, setting in settings
        if (
            flag := FLAGS.get(
                setting if isinstance(setting, str) else setting.get("level")
            )
        )
        is not None
        for word in (flag, f"{prefix}{name}")
    )


def lints(context: Context) -> Result[FrozenList[str], Malformed]:
    if declares_lints(context):
        return Ok(value=BANS)
    fragment = read(
        Path(context.standards, CONFIG).as_posix(), path="Cargo.fragment.toml"
    )
    manifest = decode_toml(fragment or "", schema=CargoManifest)
    if isinstance(manifest, Err):
        return manifest
    return Ok(value=fragment_lints(manifest.value.get("lints", CargoLints())))


def text_at(path: Path) -> str:
    return read(path.parent.as_posix(), path=path.name) or ""


def rewritten(target: Path, *, data: bytes) -> None:
    if target.is_file() and target.read_bytes() == data:
        return
    handle, work = mkstemp(dir=target.parent, prefix=".", suffix=".toml")
    with fdopen(handle, "wb") as written:
        _ = written.write(data)
    _ = Path(work).replace(target)


def configured(
    context: Context, *, layer: str, folder: Path
) -> Result[None, Malformed]:
    standard = Path(context.standards, CLIPPY_STANDARD)
    own = existing(context, names=CLIPPY_CONFIGS)
    base = Path(context.project, own) if own else standard
    based = decode_toml(text_at(base), schema=ClippyPayload)
    if isinstance(based, Err):
        return based
    wanted = decode_toml(text_at(standard), schema=ClippyPayload)
    if isinstance(wanted, Err):
        return wanted
    config = rendered(
        clippy_config(based.value),
        standard=clippy_config(wanted.value),
        core=layer == "core",
    )
    folder.mkdir(parents=True, exist_ok=True)
    rewritten(folder / "clippy.toml", data=config.encode())
    return Ok(value=None)


def cargo_known(text: str | None) -> Records:
    return staged(partial(cargo_wanted, text or ""))


def junit_report(context: Context, *, check: str) -> XmlElement | None:
    junit = Path(context.logs, f"{check}.junit.xml")
    if not junit.is_file():
        return None
    found = decode_xml(logged_text(str(junit)))
    return found.value if isinstance(found, Ok) else None


def credited(
    context: Context,
    *,
    check: str,
    selected: Sequence[str],
    checked: Verdict | None = None,
    undocumented: Sequence[str] = (),
) -> FrozenList[str]:
    metadata = metadata_of(context)
    if isinstance(metadata, Err):
        return FrozenList()
    built = logged_text(str(Path(context.logs, f"{check}.jsonl")))
    evidence = Evidence(
        built=built,
        records=cargo_known(built),
        findings=analysis_findings(checked),
        tests=junit_report(context, check=check),
        undocumented=FrozenList(undocumented),
    )
    found = passed(
        check,
        status="1",
        evidence=evidence,
        selected=selected,
        metadata=metadata.value,
    )
    return found.value if isinstance(found, Ok) else FrozenList()


def linted(context: Context, *, selected: Sequence[str]) -> Verdict:
    folder = Path(context.logs, "lint")
    report = Path(context.logs, "lint.jsonl")
    flags = lints(context)
    if isinstance(flags, Err):
        return undecoded(context, check="lint", error=flags.error)
    unconfigured = configured(context, layer="lint", folder=folder)
    if isinstance(unconfigured, Err):
        return undecoded(context, check="lint", error=unconfigured.error)
    status = captured(
        context,
        argv=(
            *cargo_of(context),
            "clippy",
            "--workspace",
            "--keep-going",
            "--all-targets",
            "--message-format=json",
            "--",
            *flags.value,
        ),
        output=str(report),
        log=log_of(context, name="lint"),
        env=environment(
            context,
            extra=FrozenOrderedDict({"CLIPPY_CONF_DIR": folder.as_posix()}),
        ),
    )
    if status == NOT_STARTED:
        return NO_CARGO
    emitted = logged_text(str(report))
    decoded = compiler_messages(emitted, records=cargo_known(emitted))
    if isinstance(decoded, Err):
        return undecoded(context, check="lint", error=decoded.error)
    messages = decoded.value
    with Path(log_of(context, name="lint")).open("ab") as log:
        _ = log.write(rendered_messages(messages).encode())
    found = clippy_findings(Path(context.project).as_posix(), messages=messages)
    return outcome_of(
        context,
        check="lint",
        checked=Verdict(status=Passed(), findings=found),
        selected=selected,
        completed=status == 0,
    )


def batch_failed(
    context: Context,
    *,
    check: str,
    checked: Verdict,
    selected: Sequence[str],
    undocumented: Sequence[str] = (),
) -> Verdict:
    return Verdict(
        status=Failed(),
        findings=checked.findings,
        passed=credited(
            context,
            check=check,
            selected=selected,
            checked=checked,
            undocumented=undocumented,
        ),
    )


def outcome_of(
    context: Context,
    *,
    check: str,
    checked: Verdict,
    selected: Sequence[str],
    completed: bool,
) -> Verdict:
    if completed and isinstance(checked.status, Passed):
        return checked
    return batch_failed(
        context, check=check, checked=checked, selected=selected
    )


def targeted(log: str, *, status: int) -> Verdict | None:
    fix = f"rustup target add {CORE_TARGET}"
    if not status or UNINSTALLED not in logged_text(log):
        return None
    with Path(log).open("ab") as written:
        _ = written.write(f"{fix}\n".encode())
    missing = f"the {CORE_TARGET} target {UNINSTALLED}"
    return Verdict(status=Failed(reason=Reason(text=missing, fix=fix)))


def cored(
    context: Context, *, libraries: Sequence[str], selected: Sequence[str]
) -> Verdict:
    checkout = sha256(Path(context.project).resolve().as_posix().encode())
    folder = cache_root(context.environment) / "clippy" / checkout / "core"
    unconfigured = configured(context, layer="core", folder=folder)
    if isinstance(unconfigured, Err):
        return undecoded(context, check="core", error=unconfigured.error)
    log = log_of(context, name="core")
    messages = Path(context.logs, "core.jsonl")
    status = captured(
        context,
        argv=(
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
        output=str(messages),
        log=log,
        env=environment(
            context,
            extra=FrozenOrderedDict({"CLIPPY_CONF_DIR": folder.as_posix()}),
        ),
    )
    if status == NOT_STARTED:
        return NO_CARGO
    untargeted = targeted(log, status=status)
    if untargeted is not None:
        return untargeted
    tracked = listed(context.snapshot, globs=("*",))
    checked = ruled(
        context,
        check="core",
        judge=partial(
            core_outcome,
            context,
            messages=messages,
            tracked=tracked,
            completed=not status,
        ),
    )
    return outcome_of(
        context,
        check="core",
        checked=checked,
        selected=selected,
        completed=not status,
    )


def core_outcome(
    context: Context, *, messages: Path, tracked: Sequence[str], completed: bool
) -> Result[Outcome, Malformed]:
    root = context.project
    metadata = metadata_of(context)
    if isinstance(metadata, Err):
        return metadata
    diagnostics = read(root, path=messages.as_posix())
    ran = rust_core.CoreRun(
        metadata=metadata.value,
        diagnostics=diagnostics,
        completed=completed,
        records=cargo_known(diagnostics),
    )
    match found := rust_core.libraries(metadata.value):
        case Ok(value=libraries):
            sources = texts(
                root, paths=rust_core.sources_of(libraries, files=tracked)
            )
            return rust_core.run(
                ran,
                found=libraries,
                files=tracked,
                sources=sources,
                exceptions=exceptions_at(root),
            )
        case Err(error=incomplete):
            return Err(error=Malformed(message=incomplete.message))
        case _:
            assert_never(found)


def api_of(
    context: Context, *, built: Sequence[str], completed: bool
) -> Result[Outcome, Malformed]:
    root = context.project
    metadata = metadata_of(context)
    if isinstance(metadata, Err):
        return metadata
    documents = rust_api.documents(metadata.value, packages=built)
    found = texts(root, paths=documents)
    sources = FrozenList(found.get(document) for document in documents)
    return rust_api.run(
        sources,
        exceptions=exceptions_at(root),
        records=staged(partial(rust_api.wanted, sources)),
        completed=completed,
    )


def documented(
    context: Context,
    *,
    environ: Mapping[str, str],
    library: str,
    check: str = "api",
) -> int:
    log = log_of(context, name=check)
    status = appended(
        context,
        argv=(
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
        log=log,
        env=environ,
    )
    if status and status != NOT_STARTED:
        with Path(log).open("ab") as written:
            _ = written.write(
                f"error: could not document `{library}`\n".encode()
            )
    return status


def apis(
    context: Context, *, libraries: Sequence[str], selected: Sequence[str]
) -> Verdict:
    environ = environment(context)
    statuses = FrozenOrderedDict(
        (library, documented(context, environ=environ, library=library))
        for library in libraries
    )
    if NOT_STARTED in statuses.values():
        return NO_CARGO
    built = FrozenList(name for name, status in statuses.items() if not status)
    completed = len(built) == len(libraries)
    if not built:
        return outcome_of(
            context,
            check="api",
            checked=Verdict(status=Failed()),
            selected=selected,
            completed=False,
        )
    checked = ruled(
        context,
        check="api",
        judge=partial(api_of, context, built=built, completed=completed),
    )
    return api_outcome(
        context,
        checked=checked,
        selected=selected,
        undocumented=unfinished(statuses),
    )


def api_outcome(
    context: Context,
    *,
    checked: Verdict,
    selected: Sequence[str],
    undocumented: Sequence[str],
) -> Verdict:
    if not undocumented and isinstance(checked.status, Passed):
        return checked
    return batch_failed(
        context,
        check="api",
        checked=checked,
        selected=selected,
        undocumented=undocumented,
    )


def nextest_settings(
    context: Context, *, junit: Path, exceptions: Exceptions
) -> Path:
    overrides = nextest_config(exceptions)
    config = Path(context.logs, "nextest.toml")
    _ = config.write_bytes(
        "".join(
            f"{line}\n"
            for line in (
                *overrides,
                "[profile.default.junit]",
                f"path = {dumps(junit.as_posix())}",
            )
        ).encode()
    )
    return config


def listed_flaky(
    context: Context, *, check: str, config: Path, globs: Sequence[str]
) -> Verdict:
    junit = Path(context.logs, f"{check}.junit.xml")
    reports = FrozenList(
        (glob, Path(context.logs, f"flaky-{index}.json"))
        for index, glob in enumerate(globs)
    )
    for glob, report in reports:
        if captured(
            context,
            argv=(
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
            output=str(report),
            log=log_of(context, name=check),
            env=environment(context),
        ):
            return Verdict(status=Failed())
    return ruled(
        context,
        check=check,
        judge=partial(flaked, context, junit=junit, reports=reports),
    )


def flaky_checked(
    context: Context, *, check: str, config: Path, globs: Sequence[str]
) -> Verdict:
    return (
        listed_flaky(context, check=check, config=config, globs=globs)
        if globs
        else PASSED
    )


def flaked(
    context: Context, *, junit: Path, reports: Sequence[tuple[str, Path]]
) -> Result[Outcome, Malformed]:
    root = context.project
    listings = FrozenOrderedDict(
        (
            glob,
            decode_json(
                read(root, path=report.as_posix()) or "", schema=NextestList
            ),
        )
        for glob, report in reports
    )
    report = decode_xml(read(root, path=junit.as_posix()) or "")
    if isinstance(report, Err):
        return report
    return flaky_run(
        report.value, listings=listings, exceptions=exceptions_at(root)
    )


def junit_run(
    context: Context, *, check: str, junit: Path
) -> NextestRun | Verdict:
    if not junit.is_file():
        return NextestRun()
    report = decode_xml(logged_text(str(junit)))
    if isinstance(report, Err):
        return undecoded(context, check=check, error=report.error)
    return nextest_run(report.value)


def unpassed(
    context: Context,
    *,
    check: str,
    selected: Sequence[str],
    run: NextestRun,
    status: int,
) -> Verdict | None:
    if not status:
        return None
    return Verdict(
        status=Failed(),
        findings=run.findings,
        passed=credited(context, check=check, selected=selected),
    )


def nextested(
    context: Context, *, check: str, selected: Sequence[str]
) -> Verdict:
    absent = installed(context, TESTER)
    if absent is not None:
        return absent
    junit = Path(context.logs, f"{check}.junit.xml")
    junit.unlink(missing_ok=True)
    excepted = exceptions_at(context.project)
    globs = FrozenList(FrozenOrderedSet(excepted.paths(FLAKY)))
    config = nextest_settings(context, junit=junit, exceptions=excepted)
    status = appended(
        context,
        argv=(
            *cargo_commands.nextest_argv(
                cargo_of(context), selected=selected, config=config.as_posix()
            ),
            "--test-threads",
            str(context.jobs),
        ),
        log=log_of(context, name=check),
        env=environment(context, extra=PROPTEST_CASES),
    )
    if status == NOT_STARTED:
        return NO_CARGO
    run = junit_run(context, check=check, junit=junit)
    if isinstance(run, Verdict):
        return run
    failed = unpassed(
        context, check=check, selected=selected, run=run, status=status
    )
    if failed is not None:
        return failed
    stale = flaky_checked(context, check=check, config=config, globs=globs)
    return nextest_verdict(run.findings, stale=stale, retried=run.flaky)


def doctested(context: Context, **_: Unpack[Selected]) -> Verdict:
    status = appended(
        context,
        argv=(
            *cargo_of(context),
            "test",
            "--doc",
            "--quiet",
            "--",
            f"--test-threads={context.jobs}",
        ),
        log=log_of(context, name="doctest"),
        env=environment(context, extra=PROPTEST_CASES),
    )
    return exited(status, missing=NO_CARGO)


def runner_version(context: Context) -> str:
    return f"{NEXTEST} {context.pins.NEXTEST}"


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
            check="test",
            scope="packages",
            run=partial(nextested, check="test"),
            version=runner_version,
            parallel=True,
        ),
        *doctests(context),
    ))


def doctests(context: Context) -> FrozenList[Unit]:
    return FrozenList(
        (Unit(check="doctest", scope="project", run=doctested, parallel=True),)
        if has_library(context)
        else ()
    )


def unstarted(log: str) -> Verdict:
    *_, error = ("", *logged_text(log).splitlines())
    return Verdict(status=Failed(reason=Reason(text=error) if error else None))


def mutation_options(context: Context) -> FrozenList[str]:
    if Path(context.project, ".cargo", "mutants.toml").exists():
        return FrozenList()
    return cargo_commands.mutation_options(
        Path(context.standards, CONFIG, "mutants.toml").as_posix(),
        manifest=read(context.project, path=MANIFEST),
    )


def mutation_outcome(
    context: Context, *, report: Path, eligible: Path
) -> Result[Outcome, Malformed]:
    root = context.project
    return mutation_run(
        MutantsRun(
            mutants=decode_json(
                read(root, path=(report / "mutants.json").as_posix()) or "",
                schema=Sequence[Mutant],
            ),
            outcomes=optional(
                decode_json,
                text=read(root, path=(report / "outcomes.json").as_posix()),
                schema=MutationReport,
            ),
            eligible=optional(
                decode_json,
                text=read(root, path=eligible.as_posix()),
                schema=Sequence[Mutant],
            ),
        ),
        exceptions=exceptions_at(root),
    )


def mutants_run(
    context: Context, *, options: Sequence[str], selected: Sequence[str]
) -> Verdict:
    log = log_of(context, name="mutation")
    output = Path(mkdtemp(prefix="mutation.", dir=context.logs))
    environ = environment(context, extra=FrozenOrderedDict({PROPTEST: "32"}))
    status = appended(
        context,
        argv=(
            *cargo_of(context),
            "mutants",
            *options,
            "--jobs",
            str(context.jobs),
            "--output",
            output.as_posix(),
        ),
        log=log,
        env=environ,
    )
    if status == NOT_STARTED:
        return unstarted(log)
    eligible = output / "eligible.json"
    report = output / "mutants.out"
    if status not in MUTATED:
        return FAILED
    listed_status = captured(
        context,
        argv=(
            *cargo_of(context),
            "mutants",
            "--workspace",
            "--no-config",
            "--list",
            "--json",
        ),
        output=str(eligible),
        log=log,
        env=environ,
    )
    if listed_status or not (report / "mutants.json").is_file():
        return FAILED
    checked = ruled(
        context,
        check="mutation",
        judge=partial(
            mutation_outcome, context, report=report, eligible=eligible
        ),
    )
    return outcome_of(
        context,
        check="mutation",
        checked=checked,
        selected=selected,
        completed=True,
    )


def mutated(context: Context, *, selected: Sequence[str]) -> Verdict:
    absent = installed(context, MUTANTS, TESTER)
    if absent is not None:
        return absent
    return mutants_run(
        context,
        options=mutants_flags(mutation_options(context), selected=selected),
        selected=selected,
    )


def unused_dependencies(context: Context, **_: Unpack[Selected]) -> Verdict:
    absent = installed(context, MACHETE)
    if absent is not None:
        return absent
    log = log_of(context, name="unused-dependencies")
    status = appended(context, argv=(*cargo_of(context), "machete"), log=log)
    if status == NOT_STARTED:
        return unstarted(log)
    return Verdict(status=Passed() if status == 0 else Failed())


def releases(context: Context) -> FrozenList[Unit]:
    return FrozenList((
        Unit(
            check="mutation",
            scope="packages",
            run=mutated,
            tools=FrozenList(("CARGO_MUTANTS",)),
            parallel=True,
        ),
        Unit(
            check="unused-dependencies",
            scope="project",
            run=unused_dependencies,
            tools=FrozenList(("CARGO_MACHETE",)),
        ),
        Unit(check=UNUSED_PUBLIC, scope="project", run=unused_public_items),
        duplication(context, formats="rust"),
        volume("rs"),
    ))


def analyzer_of(context: Context) -> FrozenList[str]:
    return FrozenList(
        word.replace("cargo", "rust-analyzer") for word in cargo_of(context)
    )


def indexed(context: Context, *, libraries: Sequence[str]) -> int:
    if not libraries:
        return 0
    settings = Path(context.logs, "rust-analyzer.json")
    _ = settings.write_text(INDEX_SETTINGS, encoding="utf-8")
    return appended(
        context,
        argv=(
            *analyzer_of(context),
            "scip",
            ".",
            "--config-path",
            settings.as_posix(),
            "--output",
            Path(context.logs, INDEX).as_posix(),
        ),
        log=log_of(context, name=UNUSED_PUBLIC),
        env=environment(context),
    )


def public_documents(
    context: Context, *, libraries: Sequence[str]
) -> FrozenOrderedDict[str, int]:
    environ = environment(context)
    return FrozenOrderedDict(
        (
            library,
            documented(
                context, environ=environ, library=library, check=UNUSED_PUBLIC
            ),
        )
        for library in libraries
    )


def scip_index(
    context: Context,
) -> Result[FrozenList[scip.Document], Malformed]:
    match parsed := scip.index(Path(context.logs, INDEX).read_bytes()):
        case Ok():
            return parsed
        case Err(error=malformed):
            return Err(error=Malformed(message=malformed.message))
        case _:
            assert_never(parsed)


def rooted_libraries(
    found: Sequence[tuple[str, FrozenList[PublicItem] | UnreadDocument]],
    *,
    roots: Mapping[str, str],
) -> Result[FrozenList[unused_public.Library], Malformed]:
    if unrooted := FrozenList(name for name, _ in found if name not in roots):
        return Err(
            error=Malformed(
                message=f"cargo metadata gives no source root for {', '.join(unrooted)}"
            )
        )
    return Ok(
        value=FrozenList(
            unused_public.Library(package=name, root=root, items=items)
            for name, items in found
            if (root := roots.get(name)) is not None
        )
    )


def public_of(
    context: Context,
    *,
    metadata: CargoMetadata,
    built: Sequence[str],
    completed: bool,
) -> Result[Outcome, Malformed]:
    root = context.project
    documents = FrozenOrderedDict(
        (name, next(iter(rust_api.documents(metadata, packages=(name,))), None))
        for name in built
    )
    found = texts(
        root, paths=(document for document in documents.values() if document)
    )
    sources = FrozenOrderedDict(
        (name, found.get(document) if document else None)
        for name, document in documents.items()
    )
    records = staged(partial(public_wanted, FrozenList(sources.values())))
    index = scip_index(context)
    if isinstance(index, Err):
        return index
    publics = FrozenOrderedDict(
        (name, read_public(source, records=records))
        for name, source in sources.items()
    )
    libraries = collected(
        public if isinstance(public, Err) else Ok(value=(name, public.value))
        for name, public in publics.items()
    )
    if isinstance(libraries, Err):
        return libraries
    match rooted := package_roots(metadata):
        case Err(error=incomplete):
            return Err(error=Malformed(message=incomplete.message))
        case Ok(value=roots):
            placed = rooted_libraries(libraries.value, roots=roots)
            if isinstance(placed, Err):
                return placed
            return Ok(
                value=unused_public.run(
                    unused_public.workspace(
                        index.value,
                        roots=roots,
                        texts=texts(
                            root,
                            paths=(document.path for document in index.value),
                        ),
                    ),
                    libraries=placed.value,
                    exceptions=exceptions_at(root),
                    completed=completed,
                )
            )
        case _:
            assert_never(rooted)


def unused_public_items(context: Context, **_: Unpack[Selected]) -> Verdict:
    absent = installed(context)
    if absent is not None:
        return absent
    metadata = metadata_of(context)
    if isinstance(metadata, Err):
        return undecoded(context, check=UNUSED_PUBLIC, error=metadata.error)
    libraries = unpublished_libraries(metadata.value)
    statuses = public_documents(context, libraries=libraries)
    log = log_of(context, name=UNUSED_PUBLIC)
    stopped = unused_public.stopped(
        statuses,
        indexed=indexed(context, libraries=libraries),
        log=logged_text(log),
    )
    if stopped is not None:
        return stopped
    built = FrozenList(name for name, code in statuses.items() if not code)
    checked = ruled(
        context,
        check=UNUSED_PUBLIC,
        judge=partial(
            public_of,
            context,
            metadata=metadata.value,
            built=built,
            completed=len(built) == len(libraries),
        ),
    )
    return unused_public.settled(checked, statuses=statuses)


def libraries_units(layered: Layers | Verdict) -> FrozenList[Unit]:
    libraries = libraries_of(layered)
    steps: FrozenOrderedDict[str, Step | Verdict] = FrozenOrderedDict({
        "core": partial(cored, libraries=libraries),
        "api": partial(apis, libraries=libraries),
    })
    return FrozenList(
        Unit(check=check, scope="packages", run=run, packages=libraries)
        for check, run in (steps | library_verdicts(layered)).items()
    )


def core_scan(context: Context, *, files: Sequence[str]) -> Scan | Verdict:
    metadata = metadata_of(context)
    if isinstance(metadata, Err):
        return undecoded(context, check="rules", error=metadata.error)
    match found := rust_core.libraries(metadata.value):
        case Ok(value=libraries):
            return Scan(
                config=Path(context.standards, RULES_CORE_CONFIG).as_posix(),
                files=rust_core.core_files(libraries, files=files),
                names_items=False,
            )
        case Err(error=incomplete):
            return undecoded(
                context,
                check="rules",
                error=Malformed(message=incomplete.message),
            )
        case _:
            assert_never(found)


def rule_scans(context: Context) -> FrozenList[Scan] | Verdict:
    files = written_in(context, language="rust")
    core = core_scan(context, files=files)
    if isinstance(core, Verdict):
        return core
    return FrozenList((
        Scan(
            config=Path(context.standards, RULES_CONFIG).as_posix(),
            files=files,
            names_items=True,
        ),
        core,
    ))


def units(context: Context) -> FrozenList[Unit]:
    return FrozenList((
        *repository_units(
            context,
            policy=partial(policed, standard=STANDARD_POLICY, kinds=KINDS),
            scan=partial(scanned, scans=rule_scans),
            rules=(*files_of("rust").files, f"**/{MANIFEST}"),
            reads=READS,
        ),
        Unit(
            check="format",
            scope="project",
            run=rustfmt(context, flags=("--check",)),
            inputs=suite_scoped_inputs,
            fix=rustfmt(context),
        ),
        Unit(check="lint", scope="packages", run=linted),
        *libraries_units(layers(context)),
        *tests(context),
        *releases(context),
    ))


def workspace_packages(context: Context) -> FrozenOrderedDict[str, str]:
    found = project_files(context)
    if found is None:
        return FrozenOrderedDict()
    return FrozenOrderedDict(found.packages)


READS: Final = ConfigReads(
    exceptions=FrozenList((f"{CONFIG}/rules/rules/**",)),
    rules=FrozenList((f"{CONFIG}/rules/**", f"{CONFIG}/rules-core/**")),
)
LANGUAGE: Final = Package(
    language="rust",
    tools=tools,
    units=units,
    toolchain=toolchain,
    packages=workspace_packages,
    suite_packages=True,
    config=READS.rules,
)
