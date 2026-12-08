import os
import platform
import sys
import tempfile
from dataclasses import dataclass, field, replace
from fnmatch import fnmatchcase
from functools import partial
from hashlib import sha256
from pathlib import Path, PurePosixPath
from typing import Literal
lazy from collections.abc import Callable, Iterable, Mapping, Sequence

from checks.base.exceptions import MUTATION, UNUSED, Exceptions
from checks.base.git_index import project, project_entries
from checks.base.package_json import MANIFEST as PACKAGE
from checks.base.package_json import PACKAGE_MANIFEST, PackageManifest
from checks.base.schema import (
    InvalidInputError,
    JsonValue,
    Malformed,
    Records,
    valid,
)
from checks.base.sides import language_of, side_of
from checks.base.values import Outcome, Verdict, required
from checks.gates.shared import (
    SCC,
    Scan,
    Standard,
    accepted,
    applied,
    began,
    cached,
    checked_policy,
    docs,
    drifted,
    duplication,
    exceptions_at,
    files,
    listed,
    mode,
    moved,
    parts,
    read,
    ruled,
    slop_scan,
    stamp,
    stopping,
    texts,
    told,
    unchanged,
    undecoded,
    volume,
    workflow,
)
from checks.plan import units
from checks.plan.declaration import Sources, Unit
from checks.plan.tools import Tool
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
from checks.runtime.decoder import decode_json, decode_jsonc, optional
from checks.runtime.package import Package
from checks.runtime.process import (
    appended,
    captured,
    copied,
    inherited,
    located,
    removed,
    script,
)
from checks.runtime.runner import log_of
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet
lazy from checks.base.git_index import File
lazy from checks.base.package_json import Manifests
lazy from checks.base.schema import Wanted
lazy from checks.gates.shared import Trees
lazy from checks.plan.declaration import Context
lazy from checks.plan.results import Tier
lazy from checks.runtime.schemas import Kinds

from standards_typescript.rules import (
    generated,
    knip,
    node_commands,
    reports,
    tool_output,
    typescript_api,
    typescript_entry,
    typescript_format,
    typescript_layers,
    typescript_measure,
    typescript_mutation,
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
from standards_typescript.rules.reports import StrykerReport, VitestReport
from standards_typescript.rules.source_candidate import standalone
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
)
from standards_typescript.rules.tool_lock import (
    LOCKED,
    ToolsLock,
    lock_mismatch,
)
from standards_typescript.rules.tool_output import KnipJson, OxlintReport
from standards_typescript.rules.tsgolint import merged
from standards_typescript.rules.tsx import tsx_twin
from standards_typescript.rules.typescript_config import (
    OXLINT_INSPECTION,
    OXLINT_SETTINGS,
    OxlintConfig,
    OxlintInspection,
    TsConfig,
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

KINDS: Kinds = schemas.KINDS | FrozenOrderedDict((
    schemas.declared(KNIP_FIELDS, KnipFields),
    schemas.declared(MEASUREMENT, Measurement),
    schemas.declared(OXLINT_INSPECTION, OxlintInspection),
    schemas.declared(OXLINT_SETTINGS, OxlintConfig),
    schemas.declared(PACKAGE_MANIFEST, PackageManifest),
    schemas.declared(STRYKER_FIELDS, StrykerFields),
    schemas.declared(TSCONFIG, TsConfig),
))
STANDARD_POLICY = Standard(TYPESCRIPT, typescript_drift, typescript_wanted)


def known(wanted: Sequence[Wanted]) -> Records:
    return schemas.known(KINDS, wanted)


def staged(want: Callable[[Records], Sequence[Wanted]]) -> Records:
    return schemas.staged(KINDS, want)


EFFECT = "npm install effect@{} && npm install -D @effect/vitest@{}"
STRYKER = (
    "npm install -D @stryker-mutator/core@{} @stryker-mutator/vitest-runner@{}"
)
TOOLS = f"{CONFIG}/tools"
MANIFEST = PACKAGE
LOCK = "package-lock.json"
STANDARD = CONFIG
GENERATED = "STANDARDS_TYPESCRIPT_GENERATED"
OWN_PARTS = ("fixtures/", "oxlint-plugins/", "measure/")
LOCKS = FrozenOrderedSet((
    "package-lock.json",
    "npm-shrinkwrap.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "bun.lock",
    "bun.lockb",
))
REGULAR = FrozenOrderedSet(("100644", "100755"))
COMPILER = "tsconfig.json"
OXLINT = "oxlint.config.ts"
OXFMT_CONFIG = ".oxfmtrc.json"
SLOP = f"{CONFIG}/slop"
SGCONFIG = "sgconfig.yml"
NO_NODE = Verdict("skipped", "node not installed", "install Node")
NO_NPM = Verdict(
    "skipped", "npm not installed", "install Node, which brings npm"
)
SCRIPTS = FrozenList((
    "*.ts",
    "*.tsx",
    "*.mts",
    "*.cts",
    "*.js",
    "*.mjs",
    "*.cjs",
    "*.jsx",
))
LINT_TOOLS = FrozenList((
    "OXLINT",
    "OXLINT_TSGOLINT",
    "CLOUDFLARE_OXLINT_CONFIG",
    "TYPESCRIPT",
    "EFFECT_TSGO",
))
TSGOLINT = "checks-tsgolint"
TSGOLINT_BINARY = "STANDARDS_TSGOLINT"
MERGED_COMPILER = "STANDARDS_MERGED_TSCONFIG"
COMPILER_FILES = "STANDARDS_COMPILER_FILES"
COMPILER_RESOLVED = "STANDARDS_COMPILER_RESOLVED"
TSGOLINT_PATH = "OXLINT_TSGOLINT_PATH"
RESOLVE_TSGOLINT = (
    "require.resolve(`@oxlint-tsgolint/${process.platform}-${process.arch}"
    '/tsgolint${process.platform === "win32" ? ".exe" : ""}`)'
)
MEASURE = "measure.jsonl"
MEASURED_STATUS = f"{MEASURE}.status"
SIDES = "measure-sides"
WITNESS = "tests.outside-program"
WORKSPACE_CONFIGS = FrozenOrderedSet(("tsconfig.json", "jsconfig.json"))
PRUNED = FrozenOrderedSet((".git", "node_modules"))
MEASURE_TOOLS = FrozenList(("TS_MEASURE",))
MEASURES: FrozenOrderedDict[
    str, Callable[[str, Exceptions, Records], Outcome]
] = FrozenOrderedDict({
    "api": typescript_api.run,
    "shell": typescript_shell.typescript_run,
    "shell-share": typescript_shell.typescript_share_run,
})
RELEASE_MEASURES: FrozenOrderedDict[
    str, Callable[[str, Exceptions, Records], Outcome]
] = FrozenOrderedDict({UNUSED_MEMBERS: unused_members.run})
ENTRY = "entry"
STRYKER_CONFIGS = FrozenList(
    f"{prefix}.{kind}.{extension}"
    for prefix in ("stryker", ".stryker")
    for kind in ("conf", "config")
    for extension in ("json", "js", "mjs", "cjs")
)
STRYKER_FALLBACK = f"{knip.CACHE}/stryker-fallback.json"
STRYKER_CORE = "node_modules/@stryker-mutator/core"
STRYKER_SCOPE = "stryker-scope.config.mjs"
KNIP_HINTS = "knip-hints.mjs"
HINTS_SUFFIX = ".hints.json"
STRYKER_TOOLS = FrozenList(("STRYKER", "VITEST", "EFFECT"))
NO_STRYKER = Verdict(
    "skipped",
    "@stryker-mutator/core not installed",
    "install it with npm install -D @stryker-mutator/core @stryker-mutator/vitest-runner",
)
NO_MANIFEST = Verdict("skipped", "no package.json, so nothing to mutate")
VITEST = "node_modules/vitest"
VITEST_CONFIGS = FrozenList(("vitest.config.*", "vite.config.*"))
VITEST_FILES = FrozenList(("vitest.config.ts", "vitest.setup.ts"))
VITEST_CONFIG = f"{knip.CACHE}/vitest.config.ts"
VITEST_TOOLS = FrozenList(("VITEST", "EFFECT"))
NO_VITEST = Verdict(
    "skipped", "vitest not installed", "install it with npm install -D vitest"
)


def manifest(package: str) -> str:
    return f"require('./node_modules/{package}/package.json')"


def installed(pin: str, script: str, install: str, tier: Tier) -> Tool:
    return Tool(pin, FrozenList(("node", "-p", script)), install, tier)


def measure_install(standards: str) -> str:
    measure = f"{standards}/{CONFIG}/measure"
    return f"npm ci --prefix {measure} && npm install -g {measure}"


def tools(standards: str) -> FrozenList[Tool]:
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
        installed(
            "VITEST",
            f"{manifest('vitest')}.version",
            "npm install -D vitest@{} @vitest/coverage-v8@{}",
            "step",
        ),
        installed(
            "EFFECT",
            f"{manifest('@effect/vitest')} && {manifest('effect')}.version",
            EFFECT,
            "step",
        ),
        installed(
            "EFFECT", f"{manifest('@effect/vitest')}.version", EFFECT, "step"
        ),
        installed(
            "STRYKER",
            f"{manifest('@stryker-mutator/core')}.version",
            STRYKER,
            "release",
        ),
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


@dataclass(frozen=True, slots=True)
class Formatting:
    scopes: FrozenOrderedDict[str, str] = field(
        default_factory=FrozenOrderedDict
    )
    owners: FrozenOrderedDict[str, str] = field(
        default_factory=FrozenOrderedDict
    )


def workspace_format(files: Sequence[File], manifests: Manifests) -> Formatting:
    scopes = typescript_format.scopes(files, manifests)
    if not scopes:
        return Formatting()
    scripts = FrozenList(
        file
        for file in files
        if typescript_format.independently_formatted(file.path)
    )
    owners = FrozenOrderedDict(
        (file.path, typescript_format.owner(file.path, scopes))
        for file in scripts
    )
    common = units.fingerprint(
        FrozenList(file for file in files if file.path not in owners)
    )
    fingerprints = FrozenOrderedDict(
        (
            scope,
            units.digest((
                "workspace format",
                common,
                units.fingerprint(
                    FrozenList(
                        file
                        for file in scripts
                        if owners.get(file.path) == scope
                    )
                ),
            )),
        )
        for scope in (units.PROJECT, *scopes)
        if scope != units.PROJECT or units.PROJECT in owners.values()
    )
    return Formatting(fingerprints, owners)


def source_candidate_inputs(files: Sequence[File]) -> str:
    return units.digest(
        FrozenList(
            file.mode + " " + file.path
            if language_of(file.path) == "typescript"
            and side_of(file.path) == "tests"
            else file.blob + " " + file.path
            for file in files
        )
    )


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


def source_candidate(
    listing: Sequence[File], config: Mapping[str, JsonValue] | Malformed | None
) -> str | None:
    if not standalone(listing, config):
        return None
    return source_candidate_inputs(listing)


def format_inputs(context: Context) -> str | None:
    key = config_key(context)
    if key is None:
        return None
    whole = units.fingerprint(files(project_entries(context.snapshot)))
    return units.digest((key, whole)) if key else whole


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


def into(context: Context, check: str, name: str, argv: Sequence[str]) -> int:
    output = Path(context.logs, name)
    log = log_of(context, check)
    status = captured(argv, context.project, str(output), log)
    with Path(log).open("ab") as written:
        _ = written.write(output.read_bytes())
    return status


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
    return exited(
        status,
        NO_NODE,
        tool_output.unformatted(logged_lines(context, "oxfmt.txt")),
    )


def format_unit(context: Context) -> Unit:
    scoped = formatting(context)
    return Unit(
        "format",
        "commit",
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
            "commit",
            "project",
            typed,
            tools=FrozenList(("TYPESCRIPT", "EFFECT_TSGO")),
        ),
    ))


def oxlint_folder(context: Context, tools: Path) -> Path:
    run = Path(tempfile.mkdtemp(prefix="run.", dir=tools))
    source = standard_folder(context)
    _ = (run / MANIFEST).write_bytes(b'{"type": "module"}\n')
    plugins = run / "oxlint-plugins"
    plugins.mkdir()
    for name in (
        OXLINT,
        "oxlint-inspection.config.mjs",
        "oxlint-settings.config.mjs",
        f"{plugins.name}/index.ts",
    ):
        _ = (run / name).write_bytes((source / name).read_bytes())
    copied(str(source / plugins.name / "rules"), str(plugins / "rules"))
    return run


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
    source = Path(context.standards, SLOP)
    folder = Path(context.logs, "slop-tsx")
    rules = folder / "rules"
    rules.mkdir(parents=True, exist_ok=True)
    for rule in sorted((source / "rules").glob("*.yml")):
        twin = tsx_twin(rule.read_bytes().decode())
        _ = (rules / rule.name).write_bytes(twin.encode())
    config = folder / SGCONFIG
    _ = config.write_bytes((source / SGCONFIG).read_bytes())
    return config.as_posix()


def slop_scans(context: Context) -> FrozenList[Scan]:
    scripts = script_paths(context)
    return FrozenList((
        Scan(Path(context.standards, SLOP, SGCONFIG).as_posix(), scripts),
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


def remeasured(context: Context, layers: Path, since: Trees | None) -> int:
    records = Path(context.logs, MEASURE)
    stamped = Path(context.logs, MEASURED_STATUS)
    kept = cached(stamped, since)
    if kept is not None:
        return kept
    Path(context.logs, SIDES, WITNESS).unlink(missing_ok=True)
    status = captured(
        ("typescript-measure", ".", layers.as_posix(), *proof(context)),
        context.project,
        str(records),
        f"{records}.stderr",
    )
    if since is not None:
        _ = stamped.write_bytes(stamp(status, since).encode())
    return status


def measured(context: Context, check: str, scripts: Sequence[str]) -> Path:
    since = began(context)
    unchanged(context, check, drift=drifted(context, since))
    layers = layer_map(context, check, scripts)
    records = Path(context.logs, MEASURE)
    status = remeasured(context, layers, since)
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


def compiler_scope(oxlint: Oxlint) -> FrozenOrderedDict[str, str]:
    context = oxlint.context
    compiler = (*effect_tsgo(context, oxlint.tools), "--pretty", "false")
    scope = FrozenOrderedDict({
        COMPILER_FILES: Path(context.logs, "compiler-files.txt"),
        COMPILER_RESOLVED: Path(context.logs, "compiler-resolved.json"),
    })
    for output, flag in zip(
        scope.values(), ("--listFilesOnly", "--showConfig"), strict=True
    ):
        status = started(oxlint.reported(output, (*compiler, flag)), NO_NODE)
        failing(context, oxlint.check, output, failed=status != 0)
    return FrozenOrderedDict(
        (name, path.as_posix()) for name, path in scope.items()
    )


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
            f"reinstall checks with uv sync --project {context.standards}/checks",
        ),
    )
    scope = compiler_scope(oxlint)
    return (
        environment
        | scope
        | FrozenOrderedDict({
            TSGOLINT_BINARY: tsgolint,
            MERGED_COMPILER: compiler_config(context).as_posix(),
            TSGOLINT_PATH: launcher,
        })
    )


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
        Unit("unused", "commit", "project", unused, tools=knip_tools),
        Unit("unused-tests", "step", "project", unused_tests, tools=knip_tools),
    ))


def manifest_paths(context: Context) -> FrozenList[str]:
    return FrozenList(
        path
        for path in project_paths(context)
        if PurePosixPath(path).name == MANIFEST
    )


def measure_judged(check: str, measures: str, excepted: Exceptions) -> Outcome:
    judge = required(MEASURES | RELEASE_MEASURES, check)
    return judge(measures, excepted, known(typescript_measure.wanted(measures)))


def measure_outcome(context: Context, check: str, records: Path) -> Outcome:
    root = context.project
    measures = read_or_empty(root, records.as_posix())
    if check == ENTRY:
        return typescript_entry.run(
            measures,
            manifests_at(root, manifest_paths(context)),
            known(typescript_measure.wanted(measures)),
        )
    return measure_judged(check, measures, exceptions_at(root))


@stopping
def judged(check: str, context: Context, _: Sequence[str]) -> Verdict:
    since = began(context)
    records = measured(context, check, script_paths(context))
    found = settled(
        applied(
            context, check, partial(measure_outcome, context, check, records)
        )
    )
    unchanged(context, check, drift=moved(context, since))
    return combined(context, check, (found,))


def measure_units(context: Context) -> FrozenList[Unit]:
    candidate = sources(context)
    tiers = FrozenOrderedDict[str, Tier]((
        *((check, "commit") for check in (*MEASURES, ENTRY)),
        *((check, "release") for check in RELEASE_MEASURES),
    ))
    return FrozenList(
        Unit(
            check,
            tier,
            "project",
            partial(judged, check),
            tools=MEASURE_TOOLS,
            sources=candidate,
        )
        for check, tier in tiers.items()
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
            node_commands.vitest_argv(config, check, report.as_posix()),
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
        Unit(
            "test",
            "step",
            "project",
            partial(vitested, "test"),
            last="step",
            tools=VITEST_TOOLS,
        ),
        Unit(
            "test-release",
            "release",
            "project",
            partial(vitested, "test-release"),
            tools=VITEST_TOOLS,
        ),
    ))


def layer_maps_at(
    root: str, paths: Iterable[str]
) -> FrozenOrderedDict[str, Sequence[Mapped] | Malformed]:
    return FrozenOrderedDict(
        (path, decode_json(text, list[Mapped]))
        for path, text in texts(root, paths).items()
    )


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
    owners: Mapping[str, str],
    selected: Sequence[str],
) -> Verdict:
    try:
        stryker = Stryker(
            context,
            project_stryker(context),
            standard_vitest(context),
            layers.as_posix(),
            typescript_mutation.skipped(owners, selected),
        )
    except OSError as error:
        return Verdict("failed", str(error))
    kept = texts(
        context.project, map(typescript_mutation.incremental_file, selected)
    )
    _ = accepted(
        context,
        "mutation",
        lambda: typescript_mutation.merged(
            FrozenList(
                decode_json(text, typescript_mutation.Incremental)
                for text in kept.values()
            )
        ),
    )
    report = Path(context.logs, "stryker.json")
    status = completed(
        stryker.ran(log_of(context, "mutation"), ("report", report)), report
    )
    text = report.read_text(encoding="utf-8")
    try:
        found = reports.stryker(decode_json(text, StrykerReport), root(context))
    except InvalidInputError as error:
        return undecoded(context, "mutation", error)
    split = applied(
        context,
        "mutation",
        lambda: typescript_mutation.split(
            decode_json(text, typescript_mutation.Incremental), owners, selected
        ),
    )
    audit = stryker.audited()
    verdict = combined(
        context,
        "mutation",
        (Outcome(status=status, findings=found), split, audit),
    )
    if isinstance(audit, Verdict):
        return verdict
    return replace(
        verdict,
        passed=typescript_mutation.credited(verdict.findings, owners, selected),
    )


@stopping
def mutated(
    owners: Mapping[str, str], context: Context, selected: Sequence[str]
) -> Verdict:
    if not Path(context.project, STRYKER_CORE).exists():
        return NO_STRYKER
    layers = layer_map(context, "mutation", script_paths(context))
    return mutation_run(context, layers, owners, selected)


def mutation_inputs(context: Context) -> FrozenOrderedDict[str, str]:
    taken = context.snapshot
    scoped = formatting(context)
    if taken is None or not scoped.scopes:
        return FrozenOrderedDict()
    listing = files(project(taken))
    return typescript_mutation.package_inputs(
        listing,
        scoped.owners,
        manifests(context, listing),
        FrozenList(scoped.scopes),
    )


def mutation_unit(context: Context) -> Unit:
    scoped = formatting(context)
    return Unit(
        "mutation",
        "release",
        "packages" if scoped.scopes else "project",
        partial(mutated, scoped.owners)
        if Path(context.project, MANIFEST).is_file()
        else NO_MANIFEST,
        tools=STRYKER_TOOLS,
        package_inputs=mutation_inputs,
    )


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


def units_of(context: Context) -> FrozenList[Unit]:
    return FrozenList((
        Unit("exceptions", "commit", "project", excepted),
        workflow(context),
        docs("doc-links", context),
        docs("glossary", context),
        mode(context),
        parts(context),
        format_unit(context),
        Unit("lint", "commit", "project", linted, tools=LINT_TOOLS),
        slop_scan(slop_scans),
        *types(context),
        *unused_units(context),
        *measure_units(context),
        *test_units(context),
        mutation_unit(context),
        duplication(context, "typescript,javascript,css"),
        volume("ts,tsx,js,mjs,jsx,css"),
    ))


@dataclass(frozen=True, slots=True)
class TypeScriptPlanning:
    @staticmethod
    def tools(standards: str, /) -> FrozenList[Tool]:
        return tools(standards)


@dataclass(frozen=True, slots=True)
class TypeScriptShell:
    @staticmethod
    def toolchain(context: Context, /) -> str:
        return f"v{required(context.pins, 'NODE')}"

    @staticmethod
    def packages(context: Context, /) -> FrozenOrderedDict[str, str]:
        return formatting(context).scopes

    @staticmethod
    def generated(context: Context, /) -> str | None:
        given = inherited().get(GENERATED)
        return (
            generated_key(context.project, given) if given is not None else ""
        )

    @staticmethod
    def unready(standards: str, pins: Mapping[str, str], /) -> str | None:
        return unlocked(standards, pins)


@dataclass(frozen=True, slots=True)
class TypeScriptGate:
    @staticmethod
    def units(context: Context, /) -> FrozenList[Unit]:
        return units_of(context)


LANGUAGE = Package(
    "typescript", TypeScriptPlanning(), TypeScriptShell(), TypeScriptGate()
)
