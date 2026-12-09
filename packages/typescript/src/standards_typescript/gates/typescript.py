import json
import os
import platform
import sys
import tempfile
from dataclasses import asdict, dataclass, replace
from fnmatch import fnmatchcase
from functools import partial
from hashlib import sha256
from pathlib import Path, PurePosixPath
from typing import Final, Literal, final
lazy from collections.abc import Callable, Iterable, Mapping, Sequence

from checks.base.exceptions import MUTATION, UNUSED, Exceptions
from checks.base.git_index import listed, project, project_entries
from checks.base.package_json import MANIFEST as PACKAGE
from checks.base.package_json import (
    PACKAGE_MANIFEST,
    PackageManifest,
    load_package_json,
)
from checks.base.schema import (
    InvalidInputError,
    JsonValue,
    Malformed,
    Records,
    valid,
)
from checks.base.sides import language_of, side_of
from checks.base.values import Outcome, Verdict, required
from checks.gates.judging import (
    applied,
    exceptions_at,
    read,
    ruled,
    texts,
    told,
    undecoded,
)
from checks.gates.shared import (
    SCC,
    Scan,
    Standard,
    accepted,
    began,
    cached,
    checked_policy,
    drifted,
    duplication,
    files,
    into,
    moved,
    remeasured,
    repository_units,
    scanned,
    stopping,
    unchanged,
    volume,
)
from checks.plan.declaration import Rule, Sources, Unit
from checks.plan.suites import SUITES, SuiteDocument
from checks.plan.tools import Tool
from checks.plan.units import digest, fingerprint
from checks.plan.verdicts import (
    FAILED,
    StoppedError,
    exited,
    present,
    settled,
    started,
    succeeded,
)
from checks.runtime import schemas
from checks.runtime.cache import cache_root
from checks.runtime.decoder import (
    decode_json,
    decode_jsonc,
    decode_toml,
    optional,
)
from checks.runtime.package import Package, Readers
from checks.runtime.process import (
    appended,
    captured,
    inherited,
    located,
    removed,
    script,
)
from checks.runtime.runner import log_of
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet
lazy from checks.base.git_index import File
lazy from checks.base.schema import Wanted
lazy from checks.plan.declaration import Context
lazy from checks.runtime.schemas import Kinds

from standards_typescript.rules import (
    generated,
    knip,
    node_commands,
    policy,
    reports,
    tool_output,
    typescript_api,
    typescript_entry,
    typescript_format,
    typescript_layers,
    typescript_measure,
    typescript_mutation,
    typescript_reach,
    typescript_stale,
    unused_members,
)
from standards_typescript.rules import shell as typescript_shell
from standards_typescript.rules.catalog import UNUSED_MEMBERS
from standards_typescript.rules.drift import (
    CONFIG,
    TSCONFIG,
    TYPESCRIPT,
    oxlint_validate,
    typescript_drift,
    typescript_wanted,
)
from standards_typescript.rules.knip import KNIP_FIELDS, KnipFields, KnipHint
from standards_typescript.rules.policy import parse
from standards_typescript.rules.reports import StrykerReport, VitestReport
from standards_typescript.rules.source_candidate import source_candidate
from standards_typescript.rules.tool_config import (
    STRYKER_FIELDS,
    OxlintRead,
    OxlintSetup,
    StrykerFields,
    StrykerSetup,
    oxlint_config,
    oxlint_inspected,
    oxlint_paths,
    oxlint_wanted,
    stryker_config,
    stryker_config_of,
)
from standards_typescript.rules.tool_lock import (
    LOCKED,
    ToolsLock,
    lock_mismatch,
)
from standards_typescript.rules.tool_output import KnipJson, OxlintReport
from standards_typescript.rules.tsgolint import Launch, merged
from standards_typescript.rules.tsx import tsx_twin
from standards_typescript.rules.typescript_config import (
    OXLINT_INSPECTION,
    OXLINT_SETTINGS,
    OxlintConfig,
    OxlintInspection,
    TsConfig,
)
from standards_typescript.rules.typescript_format import (
    Formatting,
    workspace_format,
)
from standards_typescript.rules.typescript_layers import Mapped
from standards_typescript.rules.typescript_measure import (
    MEASUREMENT,
    Measurement,
)
from standards_typescript.rules.typescript_stale import (
    Audit,
    KnipReport,
    LintAudit,
    LintReport,
    LintRule,
)

KINDS: Final[Kinds] = schemas.KINDS | FrozenOrderedDict((
    schemas.declared(KNIP_FIELDS, KnipFields),
    schemas.declared(MEASUREMENT, Measurement),
    schemas.declared(OXLINT_INSPECTION, OxlintInspection),
    schemas.declared(OXLINT_SETTINGS, OxlintConfig),
    schemas.declared(PACKAGE_MANIFEST, PackageManifest),
    schemas.declared(STRYKER_FIELDS, StrykerFields),
    schemas.declared(TSCONFIG, TsConfig),
))
STANDARD_POLICY: Final = Standard(
    TYPESCRIPT,
    typescript_drift,
    typescript_wanted,
    Readers(parse, policy.findings, policy.suppressions),
)


def known(wanted: Sequence[Wanted]) -> Records:
    return schemas.known(KINDS, wanted)


def staged(want: Callable[[Records], Sequence[Wanted]]) -> Records:
    return schemas.staged(KINDS, want)


EFFECT: Final = "npm install effect@{} && npm install -D @effect/vitest@{}"
STRYKER: Final = (
    "npm install -D @stryker-mutator/core@{} @stryker-mutator/vitest-runner@{}"
)
TOOLS: Final = f"{CONFIG}/tools"
MANIFEST: Final = PACKAGE
LOCK: Final = "package-lock.json"
STANDARD: Final = CONFIG
OWN_PARTS: Final = ("fixtures/", "measure/")
LOCKS: Final = FrozenOrderedSet((
    "package-lock.json",
    "npm-shrinkwrap.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "bun.lock",
    "bun.lockb",
))
REGULAR: Final = FrozenOrderedSet(("100644", "100755"))
COMPILER: Final = "tsconfig.json"
OXLINT: Final = "oxlint.config.ts"
OXFMT_CONFIG: Final = ".oxfmtrc.json"
RULES_FOLDER: Final = f"{CONFIG}/rules"
SGCONFIG: Final = "sgconfig.yml"
NO_NODE: Final = Verdict("skipped", "node not installed", "install Node")
NO_NPM: Final = Verdict(
    "skipped", "npm not installed", "install Node, which brings npm"
)
SCRIPTS: Final = FrozenList((
    "*.ts",
    "*.tsx",
    "*.mts",
    "*.cts",
    "*.js",
    "*.mjs",
    "*.cjs",
    "*.jsx",
))
LINT_TOOLS: Final = FrozenList((
    "OXLINT",
    "OXLINT_TSGOLINT",
    "CLOUDFLARE_OXLINT_CONFIG",
    "TYPESCRIPT",
    "EFFECT_TSGO",
))
TSGOLINT: Final = "checks-tsgolint"
TSGOLINT_PATH: Final = "OXLINT_TSGOLINT_PATH"
RESOLVE_TSGOLINT: Final = (
    "require.resolve(`@oxlint-tsgolint/${process.platform}-${process.arch}"
    '/tsgolint${process.platform === "win32" ? ".exe" : ""}`)'
)
MEASURE: Final = "measure.jsonl"
MEASURED_STATUS: Final = f"{MEASURE}.status"
SIDES: Final = "measure-sides"
WITNESS: Final = "tests.outside-program"
WORKSPACE_CONFIGS: Final = FrozenOrderedSet(("tsconfig.json", "jsconfig.json"))
PRUNED: Final = FrozenOrderedSet((".git", "node_modules"))
MEASURE_TOOLS: Final = FrozenList(("TS_MEASURE",))
STRYKER_CONFIGS: Final = FrozenList(
    f"{prefix}.{kind}.{extension}"
    for prefix in ("stryker", ".stryker")
    for kind in ("conf", "config")
    for extension in ("json", "js", "mjs", "cjs")
)
STRYKER_FALLBACK: Final = f"{knip.CACHE}/stryker-fallback.json"
STRYKER_CORE: Final = "node_modules/@stryker-mutator/core"
STRYKER_SCOPE: Final = "stryker-scope.config.mjs"
KNIP_HINTS: Final = "knip-hints.mjs"
HINTS_SUFFIX: Final = ".hints.json"
STRYKER_TOOLS: Final = FrozenList(("STRYKER", "VITEST", "EFFECT"))
NO_STRYKER: Final = Verdict(
    "skipped",
    "@stryker-mutator/core not installed",
    "install it with npm install -D @stryker-mutator/core @stryker-mutator/vitest-runner",
)
NO_MANIFEST: Final = Verdict("skipped", "no package.json, so nothing to mutate")
NO_SCRIPTS: Final = Verdict("skipped", "no script the Stryker config mutates")
VITEST: Final = "node_modules/vitest"
VITEST_CONFIGS: Final = FrozenList(("vitest.config.*", "vite.config.*"))
VITEST_FILES: Final = FrozenList(("vitest.config.ts", "vitest.setup.ts"))
VITEST_CONFIG: Final = f"{knip.CACHE}/vitest.config.ts"
VITEST_TOOLS: Final = FrozenList(("VITEST", "EFFECT"))
NO_VITEST: Final = Verdict(
    "skipped", "vitest not installed", "install it with npm install -D vitest"
)


def manifest(package: str) -> str:
    return f"require('./node_modules/{package}/package.json')"


def installed(pin: str, script: str, install: str) -> Tool:
    return Tool(pin, FrozenList(("node", "-p", script)), install)


PROJECT_TOOLS: Final = FrozenOrderedDict({
    "vitest": FrozenList((
        installed(
            "VITEST",
            f"{manifest('vitest')}.version",
            "npm install -D vitest@{} @vitest/coverage-v8@{}",
        ),
    )),
    "@effect/vitest": FrozenList((
        installed("EFFECT", f"{manifest('effect')}.version", EFFECT),
        installed("EFFECT", f"{manifest('@effect/vitest')}.version", EFFECT),
    )),
    "@stryker-mutator/core": FrozenList((
        installed(
            "STRYKER", f"{manifest('@stryker-mutator/core')}.version", STRYKER
        ),
    )),
})


def measure_install(standards: str) -> str:
    measure = f"{standards}/{CONFIG}/measure"
    return f"npm ci --prefix {measure} && npm install -g {measure}"


def declared_packages(project: str) -> FrozenList[str]:
    try:
        found = load_package_json(
            optional(decode_json, read(project, PACKAGE), PackageManifest)
        )
    except InvalidInputError:
        return FrozenList()
    return FrozenList((
        *(found.get("dependencies") or {}),
        *(found.get("devDependencies") or {}),
    ))


def project_tools(project: str) -> FrozenList[Tool]:
    declared = declared_packages(project)
    return FrozenList(
        tool
        for package, tools in PROJECT_TOOLS.items()
        if package in declared
        for tool in tools
    )


def tools(standards: str, project: str) -> FrozenList[Tool]:
    return FrozenList((
        Tool(
            "NODE",
            FrozenList(("node", "--version")),
            "nvm install {}, or another way to put Node {} on PATH",
        ),
        Tool(
            "TS_MEASURE",
            FrozenList(("typescript-measure", "--version")),
            measure_install(standards),
        ),
        *project_tools(project),
        SCC,
    ))


def tools_source(standards: str) -> Path:
    return Path(standards, TOOLS)


def unlocked(standards: str, pins: Mapping[str, str]) -> str | None:
    source = Path(standards, "tools.env")
    if missing := next((pin for pin in LOCKED.values() if pin not in pins), ""):
        return f"{source} pins no {missing}; fix: add a {missing}=version line"
    lock = tools_source(standards) / LOCK
    try:
        decoded = valid(
            decode_json(lock.read_text(encoding="utf-8"), ToolsLock)
        )
    except (OSError, InvalidInputError) as error:
        return f"{lock}: {error}"
    mismatch = lock_mismatch(decoded, pins)
    fix = (
        f"set the version in {TOOLS}/{MANIFEST} and run npm install"
        f" --package-lock-only --prefix {TOOLS}"
    )
    return mismatch and f"{lock} {mismatch} from {source}; fix: {fix}"


def tools_folder(standards: str) -> Path:
    lock = (tools_source(standards) / LOCK).read_bytes()
    return cache_root() / "typescript-tools" / sha256(lock).hexdigest()[:16]


def renamed(fresh: Path, folder: Path) -> None:
    try:
        _ = fresh.rename(folder)
    except OSError:
        if not folder.is_dir():
            raise


def carried(source: Path, target: Path, name: str) -> None:
    _ = (target / name).write_bytes((source / name).read_bytes())


@stopping
def installed_tools(standards: str, log: str) -> Path | Verdict:
    folder = tools_folder(standards)
    if folder.is_dir():
        return folder
    npm = present(located("npm", inherited()), NO_NPM)
    folder.parent.mkdir(parents=True, exist_ok=True)
    fresh = Path(tempfile.mkdtemp(prefix=f"{folder.name}.", dir=folder.parent))
    try:
        carried(tools_source(standards), fresh, MANIFEST)
        carried(tools_source(standards), fresh, LOCK)
        install = (npm, "ci", "--prefix", str(fresh), "--no-audit", "--no-fund")
        succeeded(
            appended((*install, "--loglevel=error"), str(fresh), log),
            Verdict("failed", f"npm ci of {TOOLS} failed"),
        )
        renamed(fresh, folder)
    finally:
        removed(str(fresh))
    return folder


def standard_folder(context: Context) -> Path:
    return Path(context.standards, STANDARD)


def own(context: Context) -> bool:
    return Path(context.project).resolve() == standard_folder(context).resolve()


def project_paths(context: Context) -> FrozenList[str]:
    skipped = OWN_PARTS if own(context) else ()
    return FrozenList(
        entry.path
        for entry in project_entries(context.snapshot)
        if not entry.path.startswith(skipped)
    )


def format_paths(context: Context) -> FrozenList[str]:
    return FrozenList(
        path
        for path in project_paths(context)
        if PurePosixPath(path).name not in LOCKS
    )


def format_configs(context: Context) -> FrozenList[str]:
    return FrozenList(
        name
        for name in typescript_format.CONFIGS
        if Path(context.project, name).exists()
    )


def summed(context: Context, name: str) -> str:
    digest = sha256(Path(context.project, name).read_bytes()).hexdigest()
    return f"{digest}  {name}\n"


def config_key(context: Context) -> str | None:
    found = format_configs(context)
    if not found:
        return ""
    try:
        listing = "".join(summed(context, name) for name in found)
    except OSError:
        return None
    return sha256(listing.encode()).hexdigest()


def candidate_inputs(context: Context) -> str | None:
    taken = context.snapshot
    if taken is None:
        return None
    try:
        config = optional(
            decode_jsonc, read(context.project, COMPILER), dict[str, JsonValue]
        )
    except InvalidInputError:
        return None
    return source_candidate(files(project(taken)), config)


def format_inputs(context: Context) -> str | None:
    key = config_key(context)
    if key is None:
        return None
    whole = fingerprint(files(project_entries(context.snapshot)))
    return digest((key, whole)) if key else whole


def manifests_at(
    root: str, paths: Iterable[str]
) -> FrozenOrderedDict[str, PackageManifest | Malformed]:
    return FrozenOrderedDict(
        (path, decode_json(text, PackageManifest))
        for path, text in texts(root, paths).items()
    )


def manifests(
    context: Context, listing: Sequence[File]
) -> FrozenOrderedDict[str, PackageManifest | Malformed]:
    if not any(
        file.path == PACKAGE and file.mode in REGULAR for file in listing
    ):
        return FrozenOrderedDict()
    manifest = optional(
        decode_json, read(context.project, PACKAGE), PackageManifest
    )
    members = typescript_format.member_manifests(listing, manifest)
    return manifests_at(context.project, (PACKAGE, *members))


def formatting(context: Context) -> Formatting:
    taken = context.snapshot
    if taken is None or own(context) or format_configs(context):
        return Formatting()
    listing = files(project(taken))
    try:
        found = manifests(context, listing)
    except InvalidInputError:
        return Formatting()
    return workspace_format(listing, found)


def prepared_tools(context: Context, check: str) -> Path | Verdict:
    if located("node", inherited()) is None:
        return NO_NODE
    try:
        return installed_tools(context.standards, log_of(context, check))
    except OSError as error:
        return Verdict("failed", str(error))


def logged_lines(context: Context, name: str) -> FrozenList[str]:
    text = Path(context.logs, name).read_bytes().decode(errors="replace")
    return FrozenList(text.splitlines())


def failing(
    context: Context, check: str, output: Path, *, failed: bool
) -> None:
    if failed:
        shown(context, check, output)
        raise StoppedError(FAILED)


def completed(status: int, report: Path) -> int:
    if status > 1 or not report.is_file():
        raise StoppedError(FAILED)
    return status


def read_or_empty(root: str, path: str) -> str:
    return read(root, path) or ""


@stopping
def formatted(
    owners: Mapping[str, str], context: Context, selected: Sequence[str]
) -> Verdict:
    paths = typescript_format.selected_paths(
        format_paths(context), owners, selected
    )
    if not paths:
        return Verdict("passed")
    tools = settled(prepared_tools(context, "format"))
    config = typescript_format.config_flags(
        format_configs(context),
        (standard_folder(context) / OXFMT_CONFIG).as_posix(),
    )
    status = into(
        context,
        "format",
        "oxfmt.txt",
        (
            "node",
            (tools / "node_modules/oxfmt/bin/oxfmt").as_posix(),
            "--list-different",
            "--no-error-on-unmatched-pattern",
            *config,
            *paths,
        ),
    )
    shown(context, "format", Path(context.logs, "oxfmt.txt"))
    return exited(
        status,
        NO_NODE,
        tool_output.unformatted(logged_lines(context, "oxfmt.txt")),
    )


def format_unit(context: Context) -> Unit:
    scoped = formatting(context)
    return Unit(
        "format",
        "packages" if scoped.scopes else "project",
        partial(formatted, scoped.owners),
        tools=FrozenList(("OXFMT",)),
        inputs=format_inputs,
    )


def compiler_config(context: Context) -> Path:
    config = Path(context.logs, COMPILER)
    if config.is_file():
        return config
    root = Path(context.project).resolve().as_posix()
    base = standard_folder(context) / "tsconfig.base.json"
    line = merged(
        f"{root}/{COMPILER}", base.as_posix(), f"{root}/node_modules/@types"
    )
    _ = config.write_text(f"{line}\n", encoding="utf-8")
    return config


def effect_tsgo(context: Context, tools: Path) -> FrozenList[str]:
    return FrozenList((
        "node",
        (tools / "node_modules/@effect/tsgo/dist/effect-tsgo.cjs").as_posix(),
        f"tsc@{required(context.pins, 'TYPESCRIPT')}",
        "-p",
        compiler_config(context).as_posix(),
    ))


@stopping
def typed(context: Context, _: Sequence[str]) -> Verdict:
    tools = settled(prepared_tools(context, "types"))
    status = into(
        context, "types", "effect-tsgo.txt", effect_tsgo(context, tools)
    )
    shown(context, "types", Path(context.logs, "effect-tsgo.txt"))
    return exited(
        status,
        NO_NODE,
        tool_output.compiled(logged_lines(context, "effect-tsgo.txt")),
    )


def types(context: Context) -> FrozenList[Unit]:
    if not Path(context.project, COMPILER).is_file():
        return FrozenList()
    return FrozenList((
        Unit(
            "types",
            "project",
            typed,
            tools=FrozenList(("TYPESCRIPT", "EFFECT_TSGO")),
        ),
    ))


def oxlint_folder(context: Context, tools: Path) -> Path:
    run = Path(tempfile.mkdtemp(prefix="run.", dir=tools))
    source = standard_folder(context)
    _ = (run / MANIFEST).write_bytes(b'{"type": "module"}\n')
    for name in (
        OXLINT,
        "oxlint-inspection.config.mjs",
        "oxlint-settings.config.mjs",
    ):
        _ = (run / name).write_bytes((source / name).read_bytes())
    return run


@final
@dataclass(frozen=True, slots=True)
class Oxlint:
    context: Context
    tools: Path
    run: Path
    check: str

    def argv(self, virtual: str, source: str, *flags: str) -> FrozenList[str]:
        return FrozenList((
            "node",
            (
                standard_folder(self.context) / "oxlint-run.config.mjs"
            ).as_posix(),
            (self.run / OXLINT).as_posix(),
            (self.tools / "node_modules/oxlint/bin/oxlint").as_posix(),
            virtual,
            source,
            *flags,
        ))

    def prepared(self, generated: str, *flags: str) -> FrozenList[str]:
        root = Path(self.context.project).resolve()
        virtual = (root / f".standards-{self.run.name}.config.mjs").as_posix()
        return self.argv(virtual, generated, f"--config={virtual}", *flags)

    def reported(
        self,
        output: Path,
        argv: Sequence[str],
        env: Mapping[str, str] | None = None,
    ) -> int:
        log = log_of(self.context, self.check)
        return captured(argv, self.context.project, str(output), log, env)

    def printed(self, output: Path, argv: Sequence[str]) -> int:
        status = self.reported(output, argv)
        if status:
            shown(self.context, self.check, output)
        return status


def shown(context: Context, check: str, output: Path) -> None:
    with Path(log_of(context, check)).open("ab") as written:
        _ = written.write(output.read_bytes())


def written_out(writes: Mapping[str, str]) -> None:
    for path, text in writes.items():
        _ = Path(path).write_bytes(text.encode())


def rejected(context: Context, inspection: Path) -> Verdict:
    if not inspection.is_file():
        return FAILED
    validated = ruled(
        context,
        "exceptions",
        lambda: oxlint_validate(
            decode_json(
                read_or_empty(context.project, inspection.as_posix()),
                OxlintInspection,
            ),
            exceptions_at(context.project),
        ),
    )
    return Verdict("failed", findings=validated.findings)


def resolved(oxlint: Oxlint, paths: Sequence[str]) -> Verdict:
    context = oxlint.context
    logs = Path(context.logs)
    inspection = logs / "oxlint.inspection.json"
    standard = (oxlint.run / OXLINT).as_posix()
    setup = OxlintSetup(
        Path(context.project, OXLINT).as_posix(), context.project, standard
    )
    written = oxlint_inspected(setup, inspection.as_posix())
    written_out(written.writes)
    (generated,) = written.lines
    project_config = logs / "oxlint.project.json"
    standard_config = logs / "oxlint.standard.json"
    status = started(
        oxlint.printed(
            project_config, oxlint.prepared(generated, "--print-config")
        )
        or oxlint.printed(
            standard_config,
            oxlint.argv("", "", "--print-config", "-c", standard),
        ),
        NO_NODE,
    )
    if status:
        return rejected(context, inspection)
    return checked_policy(
        context,
        STANDARD_POLICY,
        KINDS,
        paths,
        FrozenOrderedDict({
            OXLINT: project_config.as_posix(),
            f"{OXLINT}#inspection": inspection.as_posix(),
            f"{STANDARD}/{OXLINT}": standard_config.as_posix(),
        }),
    )


def project_oxlint(context: Context) -> bool:
    return not own(context) and Path(context.project, OXLINT).exists()


@stopping
def oxlinted(
    context: Context, check: str, judge: Callable[[Oxlint], Verdict]
) -> Verdict:
    tools = settled(prepared_tools(context, check))
    try:
        run = oxlint_folder(context, tools)
    except OSError as error:
        return Verdict("failed", str(error))
    try:
        return judge(Oxlint(context, tools, run, check))
    finally:
        removed(str(run))


def excepted(context: Context, _: Sequence[str]) -> Verdict:
    paths = project_paths(context) or listed(context.snapshot, ("*",))
    if not project_oxlint(context):
        return checked_policy(context, STANDARD_POLICY, KINDS, paths)
    return oxlinted(context, "exceptions", partial(resolved, paths=paths))


def script_paths(context: Context) -> FrozenList[str]:
    return FrozenList(
        path
        for path in project_paths(context)
        if any(fnmatchcase(path, glob) for glob in SCRIPTS)
    )


def tsx_config(context: Context) -> str:
    source = Path(context.standards, RULES_FOLDER)
    folder = Path(context.logs, "rules-tsx")
    rules = folder / "rules"
    rules.mkdir(parents=True, exist_ok=True)
    for rule in sorted((source / "rules").glob("*.yml")):
        twin = tsx_twin(rule.read_bytes().decode())
        _ = (rules / rule.name).write_bytes(twin.encode())
    config = folder / SGCONFIG
    _ = config.write_bytes((source / SGCONFIG).read_bytes())
    return config.as_posix()


def rule_scans(context: Context) -> FrozenList[Scan]:
    scripts = script_paths(context)
    return FrozenList((
        Scan(
            Path(context.standards, RULES_FOLDER, SGCONFIG).as_posix(), scripts
        ),
        Scan(
            tsx_config(context),
            FrozenList(path for path in scripts if path.endswith(".tsx")),
        ),
    ))


def layered(
    context: Context, scripts: Sequence[str], *, ui: bool = False
) -> Outcome:
    code = typescript_layers.code(scripts)
    found = manifests_at(context.project, typescript_layers.manifests(code))
    return typescript_layers.run(code, found, ui=ui)


def layer_map(context: Context, check: str, scripts: Sequence[str]) -> Path:
    layers = Path(context.logs, "layers.json")
    if layers.is_file():
        return layers
    found = accepted(context, check, partial(layered, context, scripts))
    _ = layers.write_text(
        "".join(f"{line}\n" for line in found.lines), encoding="utf-8"
    )
    return layers


def workspace_configs(root: Path, folder: str) -> FrozenList[str]:
    with os.scandir(root / folder) as found:
        entries = FrozenList(found)
    return FrozenList(
        name
        for entry in entries
        if entry.name not in PRUNED
        for name in (
            workspace_configs(root, f"{folder}/{entry.name}")
            if entry.is_dir(follow_symlinks=False)
            else (f"{folder}/{entry.name}",)
            if entry.name.lower() in WORKSPACE_CONFIGS
            else ()
        )
    )


def source_workspace(context: Context) -> bool:
    try:
        found = workspace_configs(Path(context.project), ".")
    except OSError:
        return False
    return found == (f"./{COMPILER}",)


def tested_paths(context: Context) -> FrozenList[str]:
    return FrozenList(
        path
        for path in project_paths(context)
        if language_of(path) == "typescript" and side_of(path) == "tests"
    )


def nul_joined(paths: Sequence[str]) -> bytes:
    return b"".join(os.fsencode(path) + b"\0" for path in paths)


def proof(context: Context) -> FrozenList[str]:
    folder = Path(context.logs, SIDES)
    tests = tested_paths(context)
    if not tests or not source_workspace(context):
        return FrozenList()
    folder.mkdir(exist_ok=True)
    _ = (folder / "listed").write_bytes(nul_joined(project_paths(context)))
    listing = folder / "tests"
    _ = listing.write_bytes(nul_joined(tests))
    return FrozenList((listing.as_posix(),))


def proven(context: Context) -> bool:
    since = began(context)
    stamped = Path(context.logs, MEASURED_STATUS)
    return (
        Path(context.logs, SIDES, WITNESS).is_file()
        and cached(stamped, since) == 0
        and not drifted(context, since)
        and source_workspace(context)
    )


def sources(context: Context) -> Sources | None:
    root = Path(context.project)
    if not (root / COMPILER).is_file():
        return None
    case = "insensitive" if (root / COMPILER.upper()).exists() else "sensitive"
    host = f"{sys.platform}-{platform.machine()}:{case}"
    return Sources(host, source_workspace, proven, candidate_inputs)


def measure_argv(context: Context, layers: Path) -> FrozenList[str]:
    Path(context.logs, SIDES, WITNESS).unlink(missing_ok=True)
    return FrozenList((
        "typescript-measure",
        ".",
        layers.as_posix(),
        *proof(context),
    ))


def measured(context: Context, check: str, scripts: Sequence[str]) -> Path:
    since = began(context)
    unchanged(context, check, drift=drifted(context, since))
    layers = layer_map(context, check, scripts)
    records = Path(context.logs, MEASURE)
    status = remeasured(
        context, records, since, partial(measure_argv, context, layers)
    )
    shown(context, check, Path(f"{records}.stderr"))
    missing = Verdict(
        "skipped",
        "typescript-measure not installed",
        measure_install(context.standards),
    )
    failing(context, check, records, failed=started(status, missing) != 0)
    unchanged(context, check, drift=moved(context, since))
    return records


def ui_mounts(context: Context, scripts: Sequence[str]) -> str:
    ui = accepted(context, "lint", partial(layered, context, scripts, ui=True))
    if not ui.lines:
        return ""
    return measured(context, "lint", scripts).as_posix()


def compiler_scope(oxlint: Oxlint) -> FrozenList[str]:
    context = oxlint.context
    compiler = (*effect_tsgo(context, oxlint.tools), "--pretty", "false")
    scope = FrozenList((
        Path(context.logs, "compiler-files.txt"),
        Path(context.logs, "compiler-resolved.json"),
    ))
    for output, flag in zip(
        scope, ("--listFilesOnly", "--showConfig"), strict=True
    ):
        status = started(oxlint.reported(output, (*compiler, flag)), NO_NODE)
        failing(context, oxlint.check, output, failed=status != 0)
    return FrozenList(path.as_posix() for path in scope)


def launcher_of(context: Context, launch: Launch, program: str) -> str:
    launcher = Path(context.logs, "tsgolint")
    settings = Path(f"{launcher}.json")
    _ = settings.write_text(json.dumps(asdict(launch)), encoding="utf-8")
    _ = launcher.write_text(f"#!{program}\n", encoding="utf-8")
    launcher.chmod(0o755)
    return launcher.as_posix()


def type_aware(oxlint: Oxlint, tsgolint: str) -> FrozenOrderedDict[str, str]:
    context = oxlint.context
    environment = inherited()
    if not Path(context.project, COMPILER).is_file():
        return environment | FrozenOrderedDict({TSGOLINT_PATH: tsgolint})
    launcher = present(
        script(TSGOLINT),
        Verdict(
            "skipped",
            f"{TSGOLINT} not installed",
            f"reinstall checks with uv sync --all-packages --project {context.standards}/checks",
        ),
    )
    included, resolved = compiler_scope(oxlint)
    launch = Launch(
        tsgolint, compiler_config(context).as_posix(), included, resolved
    )
    return environment | FrozenOrderedDict({
        TSGOLINT_PATH: launcher_of(context, launch, launcher)
    })


def tsgolint_binary(oxlint: Oxlint) -> str:
    output = Path(oxlint.context.logs, "tsgolint.path")
    status = captured(
        ("node", "-p", RESOLVE_TSGOLINT),
        str(oxlint.tools),
        str(output),
        log_of(oxlint.context, oxlint.check),
    )
    succeeded(
        started(status, NO_NODE),
        Verdict("failed", f"tsgolint is not installed in {oxlint.tools}"),
    )
    return output.read_text(encoding="utf-8").strip()


def configured_oxlint(
    context: Context, setup: OxlintSetup, *, audit: bool
) -> Outcome:
    found = texts(context.project, oxlint_paths(setup))
    read = OxlintRead(
        found,
        manifests_at(context.project, typescript_layers.manifests(setup.files)),
        known(oxlint_wanted(setup, found)),
    )
    return oxlint_config(
        setup, read, exceptions_at(context.project), audit=audit
    )


def lint_configs(
    context: Context, setup: OxlintSetup, *, audit: bool = False
) -> FrozenList[str]:
    return accepted(
        context, "lint", partial(configured_oxlint, context, setup, audit=audit)
    ).lines


def oxlint_outcome(report: str, status: int) -> Outcome:
    return tool_output.oxlint(decode_json(report, OxlintReport), status)


@stopping
def oxlint_report(
    oxlint: Oxlint,
    name: str,
    argv: Sequence[str],
    env: Mapping[str, str] | None = None,
) -> Outcome | Verdict:
    output = Path(oxlint.context.logs, name)
    status = started(oxlint.reported(output, argv, env), NO_NODE)
    try:
        return oxlint_outcome(
            output.read_bytes().decode(errors="replace"), status
        )
    except InvalidInputError:
        shown(oxlint.context, oxlint.check, output)
        return FAILED


def audit_report(
    oxlint: Oxlint,
    names: tuple[str, str],
    config: str,
    scripts: Sequence[str],
    env: Mapping[str, str] | None = None,
) -> tuple[str, str]:
    report, scope = (Path(oxlint.context.logs, name) for name in names)
    unmatched = "--no-error-on-unmatched-pattern"
    succeeded(
        oxlint.reported(
            scope, oxlint.prepared(config, "--debug=files", unmatched, *scripts)
        ),
        FAILED,
    )
    status = oxlint.reported(
        report,
        oxlint.prepared(config, "--format=json", unmatched, *scripts),
        env,
    )
    failing(oxlint.context, oxlint.check, report, failed=status > 1)
    return report.as_posix(), scope.as_posix()


def untyped_rules(oxlint: Oxlint, config: str) -> str:
    rules = Path(oxlint.context.logs, "oxlint-rules.json")
    succeeded(
        oxlint.printed(
            rules, oxlint.prepared(config, "--rules", "--format=json")
        ),
        FAILED,
    )
    return rules.as_posix()


@final
@dataclass(frozen=True, slots=True)
class AuditPaths:
    main: tuple[str, str]
    imports: tuple[str, str] | None
    rules: str | None


def audit_of(root: str, paths: tuple[str, str]) -> Audit:
    report, scope = paths
    return Audit(
        decode_json(read_or_empty(root, report), LintReport),
        read_or_empty(root, scope),
    )


def stale_lint(
    context: Context, paths: AuditPaths, scripts: Sequence[str]
) -> Outcome:
    root = context.project
    audit = LintAudit(
        audit_of(root, paths.main),
        audit_of(root, paths.imports) if paths.imports else None,
        optional(
            decode_json,
            read(root, paths.rules) if paths.rules else None,
            list[LintRule],
        ),
    )
    return typescript_stale.lint(audit, scripts, exceptions_at(root))


def audit_globs(context: Context, check: str, family: str) -> FrozenList[str]:
    return accepted(
        context,
        check,
        lambda: Outcome(
            typescript_stale.globs(family, exceptions_at(context.project))
        ),
    ).lines


def audit_paths(
    oxlint: Oxlint,
    setup: OxlintSetup,
    configs: Sequence[str],
    scripts: Sequence[str],
    env: Mapping[str, str],
) -> AuditPaths:
    main, *imports = configs
    reported = audit_report(
        oxlint, ("oxlint-audit.json", "oxlint-audit-files"), main, scripts, env
    )
    imported = next(
        (
            audit_report(
                oxlint,
                ("oxlint-audit-imports.json", "oxlint-audit-import-files"),
                config,
                scripts,
            )
            for config in imports[:1]
        ),
        None,
    )
    rules = untyped_rules(oxlint, main) if setup.untyped else None
    return AuditPaths(reported, imported, rules)


@stopping
def audited(
    oxlint: Oxlint,
    setup: OxlintSetup,
    scripts: Sequence[str],
    env: Mapping[str, str],
) -> Outcome | Verdict:
    context = oxlint.context
    if not audit_globs(context, "lint", "lint"):
        return Outcome()
    configs = lint_configs(context, setup, audit=True)
    paths = audit_paths(oxlint, setup, configs, scripts, env)
    return applied(
        context, "lint", partial(stale_lint, context, paths, scripts)
    )


def lint_run(oxlint: Oxlint, scripts: Sequence[str]) -> Verdict:
    context = oxlint.context
    tsgolint = tsgolint_binary(oxlint)
    typed = Path(context.project, COMPILER).is_file()
    mounts = ui_mounts(context, scripts) if typed else ""
    folder = Path(context.project) if project_oxlint(context) else oxlint.run
    setup = OxlintSetup(
        (folder / OXLINT).as_posix(),
        context.project,
        (oxlint.run / OXLINT).as_posix(),
        FrozenList(scripts),
        mounts,
        untyped=not typed,
    )
    configs = lint_configs(context, setup)
    env = type_aware(oxlint, tsgolint)
    main, *imports = configs
    parts = (
        oxlint_report(
            oxlint,
            "oxlint.json",
            oxlint.prepared(main, "--format=json", *scripts),
            env,
        ),
        *(
            oxlint_report(
                oxlint,
                "oxlint-imports.json",
                oxlint.prepared(
                    config,
                    "--format=json",
                    "--no-error-on-unmatched-pattern",
                    *scripts,
                ),
            )
            for config in imports[:1]
        ),
        audited(oxlint, setup, scripts, env),
    )
    return combined(context, "lint", parts)


def joined_outcomes(outcomes: Sequence[Outcome]) -> Outcome:
    return Outcome(
        FrozenList(line for part in outcomes for line in part.lines),
        max((0, *(part.status for part in outcomes))),
        findings=FrozenList(
            finding for part in outcomes for finding in part.findings
        ),
    )


def combined(
    context: Context, check: str, parts: Sequence[Outcome | Verdict]
) -> Verdict:
    verdicts = FrozenList(part for part in parts if isinstance(part, Verdict))
    skipped = next(
        (part for part in verdicts if part.status == "skipped"), None
    )
    if skipped is not None:
        return skipped
    outcomes = FrozenList(part for part in parts if isinstance(part, Outcome))
    joined = told(context, check, joined_outcomes(outcomes))
    failed = next(iter(verdicts), None)
    if failed is not None:
        return replace(failed, findings=joined.findings)
    return joined


def linted(context: Context, _: Sequence[str]) -> Verdict:
    scripts = script_paths(context)
    if not scripts:
        return Verdict("passed")
    return oxlinted(context, "lint", partial(lint_run, scripts=scripts))


def stryker_fallback(context: Context) -> FrozenList[str]:
    root = Path(context.project)
    if (
        any((root / name).exists() for name in STRYKER_CONFIGS)
        or not (root / "node_modules/@stryker-mutator/core").exists()
    ):
        return FrozenList()
    target = root / STRYKER_FALLBACK
    target.parent.mkdir(parents=True, exist_ok=True)
    source = standard_folder(context) / "stryker.config.json"
    _ = target.write_bytes(source.read_bytes())
    return FrozenList((STRYKER_FALLBACK,))


def knip_written(setup: knip.KnipSetup, root: str) -> Outcome:
    found = texts(root, knip.FILES)
    return knip.run(
        setup, found, exceptions_at(root), staged(partial(knip.wanted, found))
    )


def knip_outcome(report: str, status: int) -> Outcome:
    found = tool_output.knip(decode_json(report, KnipJson))
    return Outcome(status=status, findings=found)


@final
@dataclass(frozen=True, slots=True)
class Knip:
    context: Context
    tools: Path
    check: str

    def configured(self, mode: str, *, audit: bool) -> str:
        try:
            fallback = stryker_fallback(self.context)
        except OSError as error:
            raise StoppedError(Verdict("failed", str(error))) from error
        setup = knip.KnipSetup(mode, next(iter(fallback), None), audit=audit)
        root = self.context.project
        found = settled(
            applied(
                self.context, self.check, partial(knip_written, setup, root)
            )
        )
        (config,) = found.lines
        return config

    def ran(
        self,
        report: Path,
        mode: str,
        flags: Sequence[str],
        *,
        audit: bool = False,
    ) -> int:
        config = self.configured(mode, audit=audit)
        report.unlink(missing_ok=True)
        printed = report.with_suffix(".txt")
        printed.unlink(missing_ok=True)
        hints = report.with_suffix(HINTS_SUFFIX)
        hints.unlink(missing_ok=True)
        reporter = (standard_folder(self.context) / KNIP_HINTS).as_posix()
        status = started(
            appended(
                (
                    "node",
                    (self.tools / "node_modules/knip/bin/knip.js").as_posix(),
                    "--no-progress",
                    *flags,
                    "--reporter",
                    "json",
                    "--output-file",
                    f"json={report.as_posix()}",
                    "--reporter",
                    reporter,
                    "--output-file",
                    f"{reporter}={hints.as_posix()}",
                    "--config",
                    config,
                ),
                self.context.project,
                str(printed),
            ),
            NO_NODE,
        )
        shown(self.context, self.check, printed)
        return completed(status, report)

    @stopping
    def reported(
        self, name: str, mode: str, flags: Sequence[str]
    ) -> Outcome | Verdict:
        report = Path(self.context.logs, f"{name}.json")
        status = self.ran(report, mode, ("--reporter", "symbols", *flags))
        try:
            return knip_outcome(report.read_text(encoding="utf-8"), status)
        except InvalidInputError as error:
            return undecoded(self.context, self.check, error)

    @stopping
    def audited(self) -> Outcome | Verdict:
        if not audit_globs(self.context, self.check, UNUSED):
            return Outcome()
        reports = FrozenList(
            Path(self.context.logs, name)
            for name in ("knip-audit.json", "knip-tests-audit.json")
        )
        for report, config, flags in zip(
            reports,
            ("production", "tests"),
            (("--production",), ()),
            strict=True,
        ):
            _ = self.ran(report, config, (*flags, "--no-exit-code"), audit=True)
        root = self.context.project
        return applied(
            self.context,
            self.check,
            lambda: typescript_stale.knip(
                FrozenList(
                    decode_json(
                        read_or_empty(root, report.as_posix()), KnipReport
                    )
                    for report in reports
                ),
                exceptions_at(root),
            ),
        )


@stopping
def unused(context: Context, _: Sequence[str]) -> Verdict:
    tools = settled(prepared_tools(context, "unused"))
    found = Knip(context, tools, "unused").reported(
        "knip", "production", ("--production",)
    )
    return combined(context, "unused", (found,))


@stopping
def unused_tests(context: Context, _: Sequence[str]) -> Verdict:
    tools = settled(prepared_tools(context, "unused-tests"))
    run = Knip(context, tools, "unused-tests")
    found = settled(run.reported("knip-tests", "tests", ()))
    hints = Path(context.logs, f"knip-tests{HINTS_SUFFIX}").as_posix()
    root = context.project
    return combined(
        context,
        "unused-tests",
        (
            found,
            applied(
                context,
                "unused-tests",
                lambda: knip.stale(
                    decode_json(read_or_empty(root, hints), list[KnipHint]),
                    exceptions_at(root),
                ),
            ),
            run.audited(),
        ),
    )


def unused_units(context: Context) -> FrozenList[Unit]:
    if not Path(context.project, MANIFEST).is_file():
        return FrozenList()
    knip_tools = FrozenList(("KNIP",))
    return FrozenList((
        Unit("unused", "project", unused, tools=knip_tools),
        Unit("unused-tests", "project", unused_tests, tools=knip_tools),
    ))


def manifest_paths(context: Context) -> FrozenList[str]:
    return FrozenList(
        path
        for path in project_paths(context)
        if PurePosixPath(path).name == MANIFEST
    )


type MeasureJudge = Callable[[Context, str, Records], Outcome]


def against_exceptions(
    judge: Callable[[str, Exceptions, Records], Outcome],
    context: Context,
    measures: str,
    lines: Records,
) -> Outcome:
    return judge(measures, exceptions_at(context.project), lines)


def entry_points(context: Context, measures: str, lines: Records) -> Outcome:
    found = manifests_at(context.project, manifest_paths(context))
    return typescript_entry.run(measures, found, lines)


RULES: Final = FrozenOrderedDict[str, Rule[MeasureJudge]]({
    "api": Rule(partial(against_exceptions, typescript_api.run)),
    "shell": Rule(partial(against_exceptions, typescript_shell.typescript_run)),
    "shell-share": Rule(
        partial(against_exceptions, typescript_shell.typescript_share_run)
    ),
    "entry": Rule(entry_points),
    UNUSED_MEMBERS: Rule(partial(against_exceptions, unused_members.run)),
})


def measure_outcome(
    context: Context, judge: MeasureJudge, records: Path
) -> Outcome:
    measures = read_or_empty(context.project, records.as_posix())
    return judge(context, measures, known(typescript_measure.wanted(measures)))


@stopping
def judged(
    check: str, judge: MeasureJudge, context: Context, _: Sequence[str]
) -> Verdict:
    since = began(context)
    records = measured(context, check, script_paths(context))
    found = settled(
        applied(
            context, check, partial(measure_outcome, context, judge, records)
        )
    )
    unchanged(context, check, drift=moved(context, since))
    return combined(context, check, (found,))


def rule_unit(
    check: str, row: Rule[MeasureJudge], candidate: Sources | None
) -> Unit:
    return Unit(
        check,
        row.scope,
        partial(judged, check, row.judge),
        tools=MEASURE_TOOLS,
        sources=candidate,
    )


def root(context: Context) -> str:
    return Path(context.project).resolve().as_posix()


def standard_vitest(context: Context) -> str:
    folder = Path(context.project)
    if any(next(folder.glob(glob), None) for glob in VITEST_CONFIGS):
        return ""
    folder /= knip.CACHE
    folder.mkdir(parents=True, exist_ok=True)
    for name in VITEST_FILES:
        source = standard_folder(context) / name
        _ = (folder / name).write_bytes(source.read_bytes())
    return VITEST_CONFIG


@stopping
def vitested(check: str, context: Context, _: Sequence[str]) -> Verdict:
    if not Path(context.project, VITEST).exists():
        return NO_VITEST
    try:
        config = standard_vitest(context)
    except OSError as error:
        return Verdict("failed", str(error))
    report = Path(context.logs, f"{check}.json")
    report.unlink(missing_ok=True)
    status = started(
        appended(
            node_commands.vitest_argv(config, report.as_posix()),
            context.project,
            log_of(context, check),
        ),
        NO_NODE,
    )
    try:
        found = reports.vitest_report(
            optional(
                decode_json,
                read(context.project, report.as_posix()),
                VitestReport,
            ),
            root(context),
        )
    except InvalidInputError as error:
        return undecoded(context, check, error)
    return exited(status, NO_NODE, found)


def test_units(context: Context) -> FrozenList[Unit]:
    if not Path(context.project, MANIFEST).is_file():
        return FrozenList()
    return FrozenList((
        Unit("test", "project", partial(vitested, "test"), tools=VITEST_TOOLS),
    ))


def layer_maps_at(
    root: str, paths: Iterable[str]
) -> FrozenOrderedDict[str, Sequence[Mapped] | Malformed]:
    return FrozenOrderedDict(
        (path, decode_json(text, list[Mapped]))
        for path, text in texts(root, paths).items()
    )


@final
@dataclass(frozen=True, slots=True)
class Stryker:
    context: Context
    config: str
    vitest: str
    layers: str
    skipped: FrozenList[str]

    def configured(self, report: tuple[Literal["audit", "report"], str]) -> str:
        root = self.context.project
        found = accepted(
            self.context,
            "mutation",
            lambda: stryker_config(
                StrykerSetup(
                    self.config,
                    self.vitest,
                    root,
                    layer_maps_at(root, (self.layers,)),
                    self.skipped,
                ),
                report,
                exceptions_at(root),
            ),
        )
        (written,) = found.lines
        return written

    def ran(
        self,
        log: str,
        report: tuple[Literal["audit", "report"], Path],
        *flags: str,
    ) -> int:
        kind, path = report
        path.unlink(missing_ok=True)
        config = self.configured((kind, path.as_posix()))
        status = appended(
            node_commands.stryker_argv(config, flags), self.context.project, log
        )
        return started(status, NO_NODE)

    @stopping
    def audited(self) -> Outcome | Verdict:
        context = self.context
        if not audit_globs(context, "mutation", MUTATION):
            return Outcome()
        report = Path(context.logs, "stryker-audit.json")
        scope = Path(f"{report}.files.json")
        scope.unlink(missing_ok=True)
        source = standard_folder(context) / STRYKER_SCOPE
        _ = Path(context.project, knip.CACHE, STRYKER_SCOPE).write_bytes(
            source.read_bytes()
        )
        log = Path(context.logs, "stryker-audit.log")
        status = self.ran(
            str(log),
            ("audit", report),
            "--logLevel",
            "info",
            "--fileLogLevel",
            "off",
        )
        failing(
            context,
            "mutation",
            log,
            failed=status != 0 or not all_files((report, scope)),
        )
        root = context.project
        return applied(
            context,
            "mutation",
            lambda: typescript_mutation.mutation(
                typescript_mutation.MutationRun(
                    decode_json(
                        read_or_empty(root, report.as_posix()),
                        typescript_mutation.MutationReport,
                    ),
                    decode_json(
                        read_or_empty(root, scope.as_posix()), list[str]
                    ),
                    root,
                    FrozenList(layer_maps_at(root, (self.layers,)).values()),
                    self.skipped,
                ),
                exceptions_at(root),
            ),
        )


def all_files(paths: Sequence[Path]) -> bool:
    return all(path.is_file() for path in paths)


def project_stryker(context: Context) -> str:
    return next(
        (
            name
            for name in STRYKER_CONFIGS
            if Path(context.project, name).exists()
        ),
        (standard_folder(context) / "stryker.config.json").as_posix(),
    )


def mutation_run(
    context: Context,
    layers: Path,
    sources: Sequence[str],
    selected: Sequence[str],
) -> Verdict:
    try:
        stryker = Stryker(
            context,
            project_stryker(context),
            standard_vitest(context),
            layers.as_posix(),
            typescript_mutation.skipped(sources, selected),
        )
    except OSError as error:
        return Verdict("failed", str(error))
    report = Path(context.logs, "stryker.json")
    status = completed(
        stryker.ran(log_of(context, "mutation"), ("report", report)), report
    )
    decoded = decode_json(report.read_text(encoding="utf-8"), StrykerReport)
    try:
        found = reports.stryker(decoded, root(context))
        scores = reports.stryker_scores(decoded, root(context))
    except InvalidInputError as error:
        return undecoded(context, "mutation", error)
    audit = stryker.audited()
    verdict = combined(
        context,
        "mutation",
        (typescript_mutation.scored(scores, found, status), audit),
    )
    if isinstance(audit, Verdict):
        return verdict
    return typescript_mutation.credit(
        verdict, scores, found, audit.findings, selected
    )


@stopping
def mutated(
    sources: Sequence[str], context: Context, selected: Sequence[str]
) -> Verdict:
    if not Path(context.project, STRYKER_CORE).exists():
        return NO_STRYKER
    layers = layer_map(context, "mutation", script_paths(context))
    return mutation_run(context, layers, sources, selected)


def mutate_globs(context: Context, config: str) -> FrozenList[str]:
    document = optional(
        decode_json, read(context.project, config), StrykerFields
    )
    return stryker_config_of(document, path=config).mutate


def mutable(context: Context) -> FrozenList[str]:
    kept = project_stryker(context)
    standard = (standard_folder(context) / "stryker.config.json").as_posix()
    own = mutate_globs(context, kept) if kept.endswith(".json") else ()
    return typescript_mutation.mutable(
        script_paths(context), own or mutate_globs(context, standard)
    )


def mutation_reach(
    sources: Sequence[str], context: Context
) -> FrozenOrderedDict[str, FrozenList[str]] | None:
    taken = context.snapshot
    if taken is None:
        return None
    scripts = script_paths(context)
    try:
        return typescript_reach.reached(
            texts(context.project, scripts),
            manifests(context, files(project(taken))),
            sources,
            FrozenList(path for path in scripts if side_of(path) == "tests"),
        )
    except InvalidInputError:
        return None


def mutation_units(context: Context) -> FrozenList[Unit]:
    try:
        sources = mutable(context)
    except InvalidInputError as error:
        failed = Verdict("failed", str(error))
        return FrozenList((Unit("mutation", "modules", failed),))
    if not sources:
        return FrozenList((Unit("mutation", "modules", NO_SCRIPTS),))
    return FrozenList((
        Unit(
            "mutation",
            "modules",
            partial(mutated, sources)
            if Path(context.project, MANIFEST).is_file()
            else NO_MANIFEST,
            tools=STRYKER_TOOLS,
            packages=sources,
            reached=partial(mutation_reach, sources),
        ),
    ))


def walked(root: Path, folder: str) -> FrozenList[str]:
    with os.scandir(root / folder) as found:
        entries = FrozenList(found)
    return FrozenList(
        name
        for entry in entries
        for name in (
            walked(root, f"{folder}/{entry.name}")
            if entry.is_dir(follow_symlinks=False)
            else (f"{folder}/{entry.name}",)
        )
    )


def fingerprinted(root: Path, name: str) -> bytes | None:
    path = root / name
    if path.is_symlink() or not path.is_file():
        return None
    digest = sha256(path.read_bytes()).hexdigest()
    return f"{digest}  ".encode() + os.fsencode(name) + b"\0"


def generated_key(root: str, given: str) -> str | None:
    folder = given.removesuffix("/")
    try:
        directory = os.path.realpath(Path(root, folder), strict=True)
        if not generated.inside(folder, directory, os.path.realpath(root)):
            return None
        names = sorted(walked(Path(root), f"./{folder}"), key=os.fsencode)
        listing = FrozenList(fingerprinted(Path(root), name) for name in names)
    except OSError:
        return None
    return generated.listing_key(listing)


def toolchain(context: Context) -> str:
    return f"v{required(context.pins, 'NODE')}"


def workspace_packages(context: Context) -> FrozenOrderedDict[str, str]:
    return formatting(context).scopes


def generated_inputs(context: Context) -> str | None:
    found = optional(decode_toml, read(context.project, SUITES), SuiteDocument)
    match found:
        case {"generated": str() as given} if given:
            return generated_key(context.project, given)
        case _:
            return ""


def units(context: Context) -> FrozenList[Unit]:
    candidate = sources(context)
    return FrozenList((
        *repository_units(context, excepted, partial(scanned, rule_scans)),
        format_unit(context),
        Unit("lint", "project", linted, tools=LINT_TOOLS),
        *types(context),
        *unused_units(context),
        *(rule_unit(check, row, candidate) for check, row in RULES.items()),
        *test_units(context),
        *mutation_units(context),
        duplication(context, "typescript,javascript,css"),
        volume("ts,tsx,js,mjs,jsx,css"),
    ))


LANGUAGE: Final = Package(
    "typescript",
    tools,
    units,
    toolchain,
    workspace_packages,
    generated_inputs,
    unlocked,
)
