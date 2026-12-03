import os
import platform
import re
import sys
import tempfile
from dataclasses import dataclass, replace
from fnmatch import fnmatchcase
from functools import partial
from hashlib import sha256
from pathlib import Path, PurePosixPath
from typing import Literal, NotRequired, TypedDict
lazy from collections.abc import Callable, Mapping, Sequence

from ordered import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.base.decoding import DecodeError, decode_json
from checks.base.exceptions import EXCEPTIONS, MUTATION, UNUSED, Exceptions
from checks.base.git_index import project
from checks.base.package_json import MANIFEST as PACKAGE
from checks.base.sides import language_of, side_of
from checks.base.values import Finding, Outcome, normalized, required
from checks.gates.shared import (
    SCC,
    applied,
    began,
    cached,
    changed,
    checked_policy,
    docs,
    drifted,
    duplication,
    exceptions_at,
    files,
    listed,
    mode,
    moved,
    read,
    ruled,
    stamp,
    texts,
    told,
    undecoded,
    volume,
    workflow,
)
from checks.plan import units
from checks.plan.declaration import Sources, Unit, Verdict
from checks.plan.tools import Tool
from checks.rules.repository import rust_shell
from checks.rules.repository.policy import oxlint_validate
from checks.rules.repository.tool_config import (
    OxlintSetup,
    StrykerSetup,
    oxlint_config,
    oxlint_inspected,
    oxlint_paths,
    stryker_config,
)
from checks.rules.typescript import (
    knip,
    reports,
    typescript_api,
    typescript_entry,
    typescript_format,
    typescript_layers,
    typescript_mutation,
    typescript_stale,
)
from checks.rules.typescript.tsgolint import merged
from checks.rules.typescript.typescript_stale import Audit, LintAudit
from checks.runtime.cache import cache_root
from checks.runtime.process import (
    NOT_STARTED,
    appended,
    captured,
    copied,
    inherited,
    located,
    printed,
    removed,
    script,
)
from checks.runtime.runner import log_of
lazy from checks.base.git_index import File
lazy from checks.base.sides import Language
lazy from checks.gates.shared import Trees
lazy from checks.plan.declaration import Context
lazy from checks.plan.results import Tier

EFFECT = "npm install effect@{} && npm install -D @effect/vitest@{}"
STRYKER = (
    "npm install -D @stryker-mutator/core@{} @stryker-mutator/vitest-runner@{}"
)
TOOLS = "typescript/tools"
MANIFEST = PACKAGE
LOCK = "package-lock.json"
LOCKED = FrozenOrderedDict({
    "@cloudflare/oxlint-config": "CLOUDFLARE_OXLINT_CONFIG",
    "@effect/tsgo": "EFFECT_TSGO",
    "knip": "KNIP",
    "oxfmt": "OXFMT",
    "oxlint": "OXLINT",
    "oxlint-tsgolint": "OXLINT_TSGOLINT",
    "typescript": "TYPESCRIPT",
})
STANDARD = "typescript"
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
NO_NODE = Verdict("skipped", "node not installed", "install Node")
UNFORMATTED = re.compile(r"(?P<path>\S.*) \(\d[^)]*\)")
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
MEASURES: FrozenOrderedDict[str, Callable[[str, Exceptions], Outcome]] = (
    FrozenOrderedDict({
        "api": typescript_api.run,
        "shell": rust_shell.typescript_run,
        "shell-share": rust_shell.typescript_share_run,
    })
)
ENTRY = "entry"
LOCATED = re.compile(r"(?P<path>[^\s:].*?)(?::(?P<line>\d+))?: (?P<message>.+)")
STALE = re.compile(r"exceptions\.toml \((?P<entry>.+?)\): (?P<message>.*)")
COMPILED = re.compile(
    r"(?:(?P<path>.+)\((?P<line>\d+),\d+\): )?error (?P<rule>TS\d+): (?P<message>.*)"
)
ANSI = re.compile(r"\x1b\[[0-9;]*m")
STRYKER_CONFIGS = FrozenList(
    f"{prefix}.{kind}.{extension}"
    for prefix in ("stryker", ".stryker")
    for kind in ("conf", "config")
    for extension in ("json", "js", "mjs", "cjs")
)
STRYKER_FALLBACK = f"{knip.CACHE}/stryker-fallback.json"
STRYKER_CORE = "node_modules/@stryker-mutator/core"
STRYKER_SCOPE = "stryker-scope.config.mjs"
STRYKER_TOOLS = FrozenList(("STRYKER", "VITEST", "EFFECT"))
NO_STRYKER = Verdict(
    "skipped",
    "@stryker-mutator/core not installed",
    "install it with npm install -D @stryker-mutator/core @stryker-mutator/vitest-runner",
)
VITEST = "node_modules/vitest"
VITEST_CONFIGS = FrozenList(("vitest.config.*", "vite.config.*"))
VITEST_FILES = FrozenList(("vitest.config.ts", "vitest.setup.ts"))
VITEST_CONFIG = f"{knip.CACHE}/vitest.config.ts"
VITEST_TOOLS = FrozenList(("VITEST", "EFFECT"))
NO_VITEST = Verdict(
    "skipped", "vitest not installed", "install it with npm install -D vitest"
)
NPX = FrozenList(("npx", "--no-install"))
KNIP_KINDS = FrozenOrderedDict({
    "files": "unused file",
    "subpaths": "unused subpath",
    "dependencies": "unused dependency",
    "devDependencies": "unused devDependency",
    "optionalPeerDependencies": "referenced optional peerDependency",
    "unlisted": "unlisted dependency",
    "binaries": "unlisted binary",
    "unresolved": "unresolved import",
    "exports": "unused export",
    "nsExports": "export in a used namespace",
    "types": "unused exported type",
    "nsTypes": "exported type in a used namespace",
    "enumMembers": "unused exported enum member",
    "namespaceMembers": "unused exported namespace member",
    "duplicates": "duplicate export",
    "catalog": "unused catalog entry",
    "catalogReferences": "unresolved catalog reference",
    "cycles": "circular dependency",
})


class LockedPackage(TypedDict, total=False):
    version: str
    dependencies: Mapping[str, str]


class ToolsLock(TypedDict):
    packages: Mapping[str, LockedPackage]


class OxlintSpan(TypedDict):
    line: int
    column: int


class OxlintLabel(TypedDict):
    span: OxlintSpan


class OxlintDiagnostic(TypedDict):
    message: str
    code: NotRequired[str]
    severity: str
    filename: str
    labels: NotRequired[Sequence[OxlintLabel]]


class OxlintReport(TypedDict):
    diagnostics: Sequence[OxlintDiagnostic]


class KnipSymbol(TypedDict):
    name: str
    namespace: NotRequired[str]
    line: NotRequired[int]


type KnipIssues = Sequence[KnipSymbol] | Sequence[Sequence[KnipSymbol]]


class KnipRow(TypedDict, extra_items=KnipIssues):
    file: str


class KnipJson(TypedDict):
    issues: Sequence[KnipRow]


def manifest(package: str) -> str:
    return f"require('./node_modules/{package}/package.json')"


def installed(pin: str, script: str, install: str, tier: Tier) -> Tool:
    return Tool(pin, FrozenList(("node", "-p", script)), install, tier)


def measure_install(standards: str) -> str:
    measure = f"{standards}/typescript/measure"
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


def lock_mismatch(lock: ToolsLock, pins: Mapping[str, str]) -> str | None:
    packages = lock.get("packages")
    root = packages.get("", LockedPackage())
    declared = root.get("dependencies", {})
    for package, name in LOCKED.items():
        pin = required(pins, name)
        resolved = packages.get(f"node_modules/{package}", LockedPackage())
        found = (declared.get(package), resolved.get("version"))
        if found != (pin, pin):
            locked = " and ".join(
                dict.fromkeys(version or "nothing" for version in found)
            )
            return f"locks {package} at {locked}, not {name}={pin}"
    return None


def unlocked(standards: str, pins: Mapping[str, str]) -> str | None:
    source = Path(standards, "tools.env")
    if missing := next((pin for pin in LOCKED.values() if pin not in pins), ""):
        return f"{source} pins no {missing}; fix: add a {missing}=version line"
    lock = tools_source(standards) / LOCK
    try:
        decoded = decode_json(lock.read_text(encoding="utf-8"), ToolsLock)
    except (OSError, DecodeError) as error:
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


def installed_tools(standards: str, log: str) -> Path | Verdict:
    folder = tools_folder(standards)
    if folder.is_dir():
        return folder
    npm = located("npm", inherited())
    if npm is None:
        return Verdict(
            "skipped", "npm not installed", "install Node, which brings npm"
        )
    folder.parent.mkdir(parents=True, exist_ok=True)
    fresh = Path(tempfile.mkdtemp(prefix=f"{folder.name}.", dir=folder.parent))
    try:
        for name in (MANIFEST, LOCK):
            source = (tools_source(standards) / name).read_bytes()
            _ = (fresh / name).write_bytes(source)
        install = (npm, "ci", "--prefix", str(fresh), "--no-audit", "--no-fund")
        if appended((*install, "--loglevel=error"), str(fresh), log):
            return Verdict("failed", f"npm ci of {TOOLS} failed")
        try:
            _ = fresh.rename(folder)
        except OSError:
            if not folder.is_dir():
                raise
    finally:
        removed(str(fresh))
    return folder


def standard_folder(context: Context) -> Path:
    return Path(context.standards, STANDARD)


def own(context: Context) -> bool:
    return Path(context.project).resolve() == standard_folder(context).resolve()


def project_paths(context: Context) -> FrozenList[str]:
    taken = context.snapshot
    skipped = OWN_PARTS if own(context) else ()
    return FrozenList(
        entry.path
        for entry in (project(taken) if taken else ())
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


def format_inputs(context: Context) -> str | None:
    key = config_key(context)
    if key is None:
        return None
    taken = context.snapshot
    whole = units.fingerprint(files(project(taken) if taken else ()))
    return units.digest((key, whole)) if key else whole


def manifests(
    context: Context, listing: Sequence[File]
) -> FrozenOrderedDict[str, str]:
    if not any(
        file.path == PACKAGE and file.mode in REGULAR for file in listing
    ):
        return FrozenOrderedDict()
    manifest = read(context.project, PACKAGE)
    members = typescript_format.member_manifests(listing, manifest)
    return FrozenOrderedDict(
        (path, text)
        for path in (PACKAGE, *members)
        if (text := read(context.project, path)) is not None
    )


def formatting(context: Context) -> units.Formatting:
    taken = context.snapshot
    if taken is None or own(context) or format_configs(context):
        return units.Formatting()
    listing = files(project(taken))
    try:
        texts = manifests(context, listing)
    except DecodeError:
        return units.Formatting()
    return units.format_inputs(listing, texts)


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


def unformatted(lines: Sequence[str]) -> FrozenList[Finding]:
    return FrozenList(
        Finding(
            "oxfmt",
            "not formatted as oxfmt formats it; fix: run oxfmt on it",
            found["path"],
        )
        for line in lines
        if (found := UNFORMATTED.fullmatch(line))
    )


def formatted(
    owners: Mapping[str, str], context: Context, selected: Sequence[str]
) -> Verdict:
    wanted = FrozenOrderedSet(selected)
    paths = FrozenList(
        path
        for path in format_paths(context)
        if not wanted or owners.get(path, "") in wanted or path not in owners
    )
    if not paths:
        return Verdict("passed")
    tools = prepared_tools(context, "format")
    if isinstance(tools, Verdict):
        return tools
    config = (
        ()
        if format_configs(context)
        else (
            f"--config={(standard_folder(context) / OXFMT_CONFIG).as_posix()}",
        )
    )
    status = into(
        context,
        "format",
        "oxfmt.txt",
        (
            "node",
            (tools / "node_modules/oxfmt/bin/oxfmt").as_posix(),
            "--check",
            "--no-error-on-unmatched-pattern",
            *config,
            *paths,
        ),
    )
    if status == NOT_STARTED:
        return NO_NODE
    return Verdict(
        "passed" if status == 0 else "failed",
        findings=unformatted(logged_lines(context, "oxfmt.txt")),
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


def compiled(lines: Sequence[str]) -> FrozenList[Finding]:
    return FrozenList(
        Finding(
            found["rule"],
            found["message"],
            found["path"],
            int(found["line"]) if found["line"] else None,
        )
        for line in lines
        if (found := COMPILED.fullmatch(line))
    )


def effect_tsgo(context: Context, tools: Path) -> FrozenList[str]:
    return FrozenList((
        "node",
        (tools / "node_modules/@effect/tsgo/dist/effect-tsgo.cjs").as_posix(),
        f"tsc@{required(context.pins, 'TYPESCRIPT')}",
        "-p",
        compiler_config(context).as_posix(),
    ))


def typed(context: Context, _: Sequence[str]) -> Verdict:
    tools = prepared_tools(context, "types")
    if isinstance(tools, Verdict):
        return tools
    status = into(
        context, "types", "effect-tsgo.txt", effect_tsgo(context, tools)
    )
    if status == NOT_STARTED:
        return NO_NODE
    return Verdict(
        "passed" if status == 0 else "failed",
        findings=compiled(logged_lines(context, "effect-tsgo.txt")),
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


def resolved(oxlint: Oxlint, paths: Sequence[str]) -> Verdict:
    context = oxlint.context
    logs = Path(context.logs)
    inspection = logs / "oxlint.inspection.json"
    standard = (oxlint.run / OXLINT).as_posix()
    setup = OxlintSetup(
        Path(context.project, OXLINT).as_posix(), context.project, standard
    )
    written = oxlint_inspected(setup, inspection.as_posix())
    for path, text in written.writes.items():
        _ = Path(path).write_bytes(text.encode())
    (generated,) = written.lines
    project_config = logs / "oxlint.project.json"
    standard_config = logs / "oxlint.standard.json"
    status = oxlint.printed(
        project_config, oxlint.prepared(generated, "--print-config")
    ) or oxlint.printed(
        standard_config, oxlint.argv("", "", "--print-config", "-c", standard)
    )
    if status == NOT_STARTED:
        return NO_NODE
    if status and inspection.is_file():
        validated = ruled(
            context,
            "exceptions",
            lambda: oxlint_validate(
                read(context.project, inspection.as_posix()) or "",
                exceptions_at(context.project),
            ),
        )
        return Verdict("failed", findings=validated.findings)
    if status:
        return Verdict("failed")
    return checked_policy(
        context,
        "typescript",
        paths,
        FrozenOrderedDict({
            OXLINT: project_config.as_posix(),
            f"{OXLINT}#inspection": inspection.as_posix(),
            f"{STANDARD}/{OXLINT}": standard_config.as_posix(),
        }),
    )


def excepted(context: Context, _: Sequence[str]) -> Verdict:
    paths = project_paths(context) or listed(context.snapshot, ("*",))
    if own(context) or not Path(context.project, OXLINT).exists():
        return checked_policy(context, "typescript", paths)
    tools = prepared_tools(context, "exceptions")
    if isinstance(tools, Verdict):
        return tools
    try:
        run = oxlint_folder(context, tools)
    except OSError as error:
        return Verdict("failed", str(error))
    try:
        return resolved(Oxlint(context, tools, run, "exceptions"), paths)
    finally:
        removed(str(run))


def script_paths(context: Context) -> FrozenList[str]:
    return FrozenList(
        path
        for path in project_paths(context)
        if any(fnmatchcase(path, glob) for glob in SCRIPTS)
    )


def layered(
    context: Context, scripts: Sequence[str], *, ui: bool = False
) -> Outcome:
    code = typescript_layers.code(scripts)
    found = texts(context.project, typescript_layers.manifests(code))
    return typescript_layers.run(code, found, ui=ui)


def layer_map(
    context: Context, check: str, scripts: Sequence[str]
) -> Path | Verdict:
    layers = Path(context.logs, "layers.json")
    if layers.is_file():
        return layers
    found = applied(context, check, partial(layered, context, scripts))
    if isinstance(found, Verdict):
        return found
    if found.status:
        return told(context, check, found)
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
    return Sources(host, source_workspace, proven)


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


def measured(
    context: Context, check: str, scripts: Sequence[str]
) -> Path | Verdict:
    since = began(context)
    if drifted(context, since):
        return changed(context, check)
    layers = layer_map(context, check, scripts)
    if isinstance(layers, Verdict):
        return layers
    records = Path(context.logs, MEASURE)
    status = remeasured(context, layers, since)
    shown(context, check, Path(f"{records}.stderr"))
    if status == NOT_STARTED:
        return Verdict(
            "skipped",
            "typescript-measure not installed",
            measure_install(context.standards),
        )
    if status:
        shown(context, check, records)
        return Verdict("failed")
    if moved(context, since):
        return changed(context, check)
    return records


def ui_mounts(context: Context, scripts: Sequence[str]) -> str | Verdict:
    ui = applied(context, "lint", partial(layered, context, scripts, ui=True))
    if isinstance(ui, Verdict):
        return ui
    if ui.status:
        return told(context, "lint", ui)
    if not ui.lines:
        return ""
    records = measured(context, "lint", scripts)
    if isinstance(records, Verdict):
        return records
    return records.as_posix()


def compiler_scope(oxlint: Oxlint) -> FrozenOrderedDict[str, str] | Verdict:
    context = oxlint.context
    compiler = (*effect_tsgo(context, oxlint.tools), "--pretty", "false")
    scope = FrozenOrderedDict({
        COMPILER_FILES: Path(context.logs, "compiler-files.txt"),
        COMPILER_RESOLVED: Path(context.logs, "compiler-resolved.json"),
    })
    for output, flag in zip(
        scope.values(), ("--listFilesOnly", "--showConfig"), strict=True
    ):
        status = oxlint.reported(output, (*compiler, flag))
        if status == NOT_STARTED:
            return NO_NODE
        if status:
            shown(context, oxlint.check, output)
            return Verdict("failed")
    return FrozenOrderedDict(
        (name, path.as_posix()) for name, path in scope.items()
    )


def type_aware(
    oxlint: Oxlint, tsgolint: str
) -> FrozenOrderedDict[str, str] | Verdict:
    context = oxlint.context
    environment = inherited()
    if not Path(context.project, COMPILER).is_file():
        return environment | FrozenOrderedDict({TSGOLINT_PATH: tsgolint})
    launcher = script(TSGOLINT)
    if launcher is None:
        return Verdict(
            "skipped",
            f"{TSGOLINT} not installed",
            f"reinstall checks with uv sync --project {context.standards}/checks",
        )
    scope = compiler_scope(oxlint)
    if isinstance(scope, Verdict):
        return scope
    return (
        environment
        | scope
        | FrozenOrderedDict({
            TSGOLINT_BINARY: tsgolint,
            MERGED_COMPILER: compiler_config(context).as_posix(),
            TSGOLINT_PATH: launcher,
        })
    )


def tsgolint_binary(oxlint: Oxlint) -> str | Verdict:
    output = Path(oxlint.context.logs, "tsgolint.path")
    status = captured(
        ("node", "-p", RESOLVE_TSGOLINT),
        str(oxlint.tools),
        str(output),
        log_of(oxlint.context, oxlint.check),
    )
    if status == NOT_STARTED:
        return NO_NODE
    if status:
        return Verdict("failed", f"tsgolint is not installed in {oxlint.tools}")
    return output.read_text(encoding="utf-8").strip()


def configured_oxlint(
    context: Context, setup: OxlintSetup, *, audit: bool
) -> Outcome:
    found = texts(context.project, oxlint_paths(setup))
    return oxlint_config(
        setup, found, exceptions_at(context.project), audit=audit
    )


def lint_configs(
    context: Context, setup: OxlintSetup, *, audit: bool = False
) -> FrozenList[str] | Verdict:
    found = applied(
        context, "lint", partial(configured_oxlint, context, setup, audit=audit)
    )
    if isinstance(found, Verdict):
        return found
    if found.status:
        return told(context, "lint", found)
    return found.lines


def line_of(label: OxlintLabel) -> int:
    span = label.get("span")
    return span.get("line")


def oxlint_finding(diagnostic: OxlintDiagnostic) -> Finding:
    labels = diagnostic.get("labels", ())
    return Finding(
        diagnostic.get("code") or "oxlint",
        diagnostic.get("message"),
        normalized(diagnostic.get("filename")),
        next((line_of(label) for label in labels), None),
    )


def oxlint_line(diagnostic: OxlintDiagnostic) -> str:
    spans = FrozenList(
        label.get("span") for label in diagnostic.get("labels", ())
    )
    place = "".join(
        f":{span.get('line')}:{span.get('column')}" for span in spans[:1]
    )
    severity = diagnostic.get("severity").capitalize()
    code = diagnostic.get("code") or "oxlint"
    return (
        f"{normalized(diagnostic.get('filename'))}{place}:"
        f" {diagnostic.get('message')} [{severity}/{code}]"
    )


def oxlint_report(
    oxlint: Oxlint,
    name: str,
    argv: Sequence[str],
    env: Mapping[str, str] | None = None,
) -> Outcome | Verdict:
    output = Path(oxlint.context.logs, name)
    status = oxlint.reported(output, argv, env)
    if status == NOT_STARTED:
        return NO_NODE
    try:
        diagnostics = decode_json(
            output.read_bytes().decode(errors="replace"), OxlintReport
        ).get("diagnostics")
    except DecodeError:
        shown(oxlint.context, oxlint.check, output)
        return Verdict("failed")
    return Outcome(
        FrozenList(oxlint_line(item) for item in diagnostics),
        status,
        findings=FrozenList(oxlint_finding(item) for item in diagnostics),
    )


def audit_report(
    oxlint: Oxlint,
    names: tuple[str, str],
    config: str,
    scripts: Sequence[str],
    env: Mapping[str, str] | None = None,
) -> tuple[str, str] | Verdict:
    report, scope = (Path(oxlint.context.logs, name) for name in names)
    unmatched = "--no-error-on-unmatched-pattern"
    if oxlint.reported(
        scope, oxlint.prepared(config, "--debug=files", unmatched, *scripts)
    ):
        return Verdict("failed")
    status = oxlint.reported(
        report,
        oxlint.prepared(config, "--format=json", unmatched, *scripts),
        env,
    )
    if status > 1:
        shown(oxlint.context, oxlint.check, report)
        return Verdict("failed")
    return report.as_posix(), scope.as_posix()


def untyped_rules(oxlint: Oxlint, config: str) -> str | Verdict:
    rules = Path(oxlint.context.logs, "oxlint-rules.json")
    if oxlint.printed(
        rules, oxlint.prepared(config, "--rules", "--format=json")
    ):
        return Verdict("failed")
    return rules.as_posix()


@dataclass(frozen=True, slots=True)
class AuditPaths:
    main: tuple[str, str]
    imports: tuple[str, str] | None
    rules: str | None


def audit_of(root: str, paths: tuple[str, str]) -> Audit:
    report, scope = paths
    return Audit(read(root, report) or "", read(root, scope) or "")


def stale_lint(
    context: Context, paths: AuditPaths, scripts: Sequence[str]
) -> Outcome:
    root = context.project
    audit = LintAudit(
        audit_of(root, paths.main),
        audit_of(root, paths.imports) if paths.imports else None,
        read(root, paths.rules) if paths.rules else None,
    )
    return typescript_stale.lint(audit, scripts, exceptions_at(root))


def globs_of(context: Context, check: str, family: str) -> Outcome | Verdict:
    return applied(
        context,
        check,
        lambda: Outcome(
            typescript_stale.globs(family, exceptions_at(context.project))
        ),
    )


def audit_paths(
    oxlint: Oxlint,
    setup: OxlintSetup,
    configs: Sequence[str],
    scripts: Sequence[str],
    env: Mapping[str, str],
) -> AuditPaths | Verdict:
    main, *imports = configs
    reported = audit_report(
        oxlint, ("oxlint-audit.json", "oxlint-audit-files"), main, scripts, env
    )
    if isinstance(reported, Verdict):
        return reported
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
    if isinstance(imported, Verdict):
        return imported
    rules = untyped_rules(oxlint, main) if setup.untyped else None
    if isinstance(rules, Verdict):
        return rules
    return AuditPaths(reported, imported, rules)


def audited(
    oxlint: Oxlint,
    setup: OxlintSetup,
    scripts: Sequence[str],
    env: Mapping[str, str],
) -> Outcome | Verdict:
    context = oxlint.context
    globs = globs_of(context, "lint", "lint")
    if isinstance(globs, Verdict):
        return globs
    if globs.status:
        return told(context, "lint", globs)
    if not globs.lines:
        return Outcome()
    configs = lint_configs(context, setup, audit=True)
    if isinstance(configs, Verdict):
        return configs
    paths = audit_paths(oxlint, setup, configs, scripts, env)
    if isinstance(paths, Verdict):
        return paths
    return applied(
        context, "lint", partial(stale_lint, context, paths, scripts)
    )


def stale_findings(lines: Sequence[str]) -> FrozenList[Finding]:
    return FrozenList(
        Finding(
            "stale-exception",
            f"({found['entry']}) {found['message']}",
            EXCEPTIONS,
        )
        for line in lines
        if (found := STALE.fullmatch(line))
    )


def lint_run(oxlint: Oxlint, scripts: Sequence[str]) -> Verdict:
    context = oxlint.context
    tsgolint = tsgolint_binary(oxlint)
    if isinstance(tsgolint, Verdict):
        return tsgolint
    typed = Path(context.project, COMPILER).is_file()
    mounts = ui_mounts(context, scripts) if typed else ""
    if isinstance(mounts, Verdict):
        return mounts
    kept = not own(context) and Path(context.project, OXLINT).exists()
    config = Path(context.project) / OXLINT if kept else oxlint.run / OXLINT
    setup = OxlintSetup(
        config.as_posix(),
        context.project,
        (oxlint.run / OXLINT).as_posix(),
        FrozenList(scripts),
        mounts,
        untyped=not typed,
    )
    configs = lint_configs(context, setup)
    if isinstance(configs, Verdict):
        return configs
    env = type_aware(oxlint, tsgolint)
    if isinstance(env, Verdict):
        return env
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
    lines = FrozenList(line for part in outcomes for line in part.lines)
    stale = stale_findings(lines)
    joined = told(
        context,
        check,
        Outcome(
            lines,
            max((int(bool(stale)), *(part.status for part in outcomes))),
            findings=FrozenList(
                finding for part in outcomes for finding in part.findings
            )
            + stale,
        ),
    )
    failed = next(iter(verdicts), None)
    if failed is not None:
        return replace(failed, findings=joined.findings)
    return joined


def linted(context: Context, _: Sequence[str]) -> Verdict:
    scripts = script_paths(context)
    if not scripts:
        return Verdict("passed")
    tools = prepared_tools(context, "lint")
    if isinstance(tools, Verdict):
        return tools
    try:
        run = oxlint_folder(context, tools)
    except OSError as error:
        return Verdict("failed", str(error))
    try:
        return lint_run(Oxlint(context, tools, run, "lint"), scripts)
    finally:
        removed(str(run))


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


@dataclass(frozen=True, slots=True)
class Knip:
    context: Context
    tools: Path
    check: str

    def configured(self, mode: str, *, audit: bool) -> str | Verdict:
        try:
            fallback = stryker_fallback(self.context)
        except OSError as error:
            return Verdict("failed", str(error))
        setup = knip.KnipSetup(mode, next(iter(fallback), None), audit=audit)
        root = self.context.project
        found = applied(
            self.context,
            self.check,
            lambda: knip.run(
                setup, texts(root, knip.FILES), exceptions_at(root)
            ),
        )
        if isinstance(found, Verdict):
            return found
        (config,) = found.lines
        return config

    def ran(
        self,
        report: Path,
        mode: str,
        flags: Sequence[str],
        *,
        audit: bool = False,
    ) -> int | Verdict:
        config = self.configured(mode, audit=audit)
        if isinstance(config, Verdict):
            return config
        report.unlink(missing_ok=True)
        printed = report.with_suffix(".txt")
        printed.unlink(missing_ok=True)
        status = appended(
            (
                "node",
                (self.tools / "node_modules/knip/bin/knip.js").as_posix(),
                "--no-progress",
                *flags,
                "--reporter",
                "json",
                "--output-file",
                f"json={report.as_posix()}",
                "--config",
                config,
            ),
            self.context.project,
            str(printed),
        )
        if status == NOT_STARTED:
            return NO_NODE
        shown(self.context, self.check, printed)
        if status > 1 or not report.is_file():
            return Verdict("failed")
        return status

    def reported(
        self, name: str, mode: str, flags: Sequence[str]
    ) -> Outcome | Verdict:
        report = Path(self.context.logs, f"{name}.json")
        status = self.ran(report, mode, ("--reporter", "symbols", *flags))
        if isinstance(status, Verdict):
            return status
        try:
            rows = decode_json(
                report.read_text(encoding="utf-8"), KnipJson
            ).get("issues")
        except DecodeError as error:
            return undecoded(self.context, self.check, error)
        return Outcome(
            status=status,
            findings=FrozenList(
                finding for row in rows for finding in knip_findings(row)
            ),
        )

    def audited(self) -> Outcome | Verdict:
        globs = globs_of(self.context, self.check, UNUSED)
        if isinstance(globs, Verdict):
            return globs
        if globs.status:
            return told(self.context, self.check, globs)
        if not globs.lines:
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
            status = self.ran(
                report, config, (*flags, "--no-exit-code"), audit=True
            )
            if isinstance(status, Verdict):
                return status
        root = self.context.project
        return applied(
            self.context,
            self.check,
            lambda: typescript_stale.knip(
                FrozenList(
                    read(root, report.as_posix()) or "" for report in reports
                ),
                exceptions_at(root),
            ),
        )


def knip_symbol(
    item: KnipSymbol | Sequence[KnipSymbol],
) -> FrozenList[KnipSymbol]:
    return FrozenList((item,) if isinstance(item, dict) else item)


def knip_findings(row: KnipRow) -> FrozenList[Finding]:
    path = normalized(row.get("file"))
    return FrozenList(
        Finding(
            f"knip/{kind}",
            f"{KNIP_KINDS.get(kind, kind)} `{', '.join(named(item) for item in group)}`",
            path,
            next((item.get("line") for item in group), None),
        )
        for kind, items in row.items()
        if kind not in {"file", "owners"} and not isinstance(items, str)
        for group in map(knip_symbol, items)
        if group
    )


def named(symbol: KnipSymbol) -> str:
    namespace = symbol.get("namespace")
    name = symbol.get("name")
    return f"{namespace}.{name}" if namespace else name


def unused(context: Context, _: Sequence[str]) -> Verdict:
    tools = prepared_tools(context, "unused")
    if isinstance(tools, Verdict):
        return tools
    found = Knip(context, tools, "unused").reported(
        "knip", "production", ("--production",)
    )
    return combined(context, "unused", (found,))


def unused_tests(context: Context, _: Sequence[str]) -> Verdict:
    tools = prepared_tools(context, "unused-tests")
    if isinstance(tools, Verdict):
        return tools
    run = Knip(context, tools, "unused-tests")
    found = run.reported("knip-tests", "tests", ())
    if isinstance(found, Verdict):
        return found
    printed = Path(context.logs, "knip-tests.txt").read_bytes()
    hints = ANSI.sub("", printed.decode(errors="replace"))
    return combined(
        context,
        "unused-tests",
        (
            found,
            applied(
                context,
                "unused-tests",
                lambda: knip.stale(hints, exceptions_at(context.project)),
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


def measure_findings(check: str, lines: Sequence[str]) -> FrozenList[Finding]:
    return FrozenList(
        Finding(
            check,
            found["message"],
            found["path"],
            int(found["line"]) if found["line"] else None,
        )
        for line in lines
        if not STALE.fullmatch(line) and (found := LOCATED.fullmatch(line))
    )


def manifest_paths(context: Context) -> FrozenList[str]:
    return FrozenList(
        path
        for path in project_paths(context)
        if PurePosixPath(path).name == MANIFEST
    )


def measure_outcome(context: Context, check: str, records: Path) -> Outcome:
    root = context.project
    measures = read(root, records.as_posix()) or ""
    if check == ENTRY:
        return typescript_entry.run(
            measures, texts(root, manifest_paths(context))
        )
    return required(MEASURES, check)(measures, exceptions_at(root))


def judged(check: str, context: Context, _: Sequence[str]) -> Verdict:
    since = began(context)
    records = measured(context, check, script_paths(context))
    if isinstance(records, Verdict):
        return records
    found = applied(
        context, check, partial(measure_outcome, context, check, records)
    )
    if isinstance(found, Verdict):
        return found
    if moved(context, since):
        return changed(context, check)
    return combined(
        context,
        check,
        (replace(found, findings=measure_findings(check, found.lines)),),
    )


def measure_units(context: Context) -> FrozenList[Unit]:
    candidate = sources(context)
    return FrozenList(
        Unit(
            check,
            "commit",
            "project",
            partial(judged, check),
            tools=MEASURE_TOOLS,
            sources=candidate,
        )
        for check in (*MEASURES, ENTRY)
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


def vitested(check: str, context: Context, _: Sequence[str]) -> Verdict:
    if not Path(context.project, VITEST).exists():
        return NO_VITEST
    try:
        config = standard_vitest(context)
    except OSError as error:
        return Verdict("failed", str(error))
    report = Path(context.logs, f"{check}.json")
    report.unlink(missing_ok=True)
    status = appended(
        (
            *NPX,
            "vitest",
            "run",
            *((f"--config={config}",) if config else ()),
            "--mode",
            "full" if check == "test-release" else "fast",
            "--reporter=verbose",
            "--reporter=json",
            f"--outputFile.json={report.as_posix()}",
            "--includeTaskLocation",
        ),
        context.project,
        log_of(context, check),
    )
    if status == NOT_STARTED:
        return NO_NODE
    try:
        found = (
            reports.vitest(report.read_text(encoding="utf-8"), root(context))
            if report.is_file()
            else FrozenList[Finding]()
        )
    except DecodeError as error:
        return undecoded(context, check, error)
    return Verdict("passed" if status == 0 else "failed", findings=found)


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


@dataclass(frozen=True, slots=True)
class Stryker:
    context: Context
    config: str
    vitest: str
    layers: str

    def configured(
        self, report: tuple[Literal["audit", "report"], str]
    ) -> str | Verdict:
        root = self.context.project
        found = applied(
            self.context,
            "mutation",
            lambda: stryker_config(
                StrykerSetup(
                    self.config, self.vitest, root, texts(root, (self.layers,))
                ),
                report,
                exceptions_at(root),
            ),
        )
        if isinstance(found, Verdict):
            return found
        if found.status:
            return told(self.context, "mutation", found)
        (written,) = found.lines
        return written

    def ran(
        self,
        log: str,
        report: tuple[Literal["audit", "report"], Path],
        *flags: str,
    ) -> int | Verdict:
        kind, path = report
        path.unlink(missing_ok=True)
        config = self.configured((kind, path.as_posix()))
        if isinstance(config, Verdict):
            return config
        status = appended(
            (*NPX, "stryker", "run", config, *flags), self.context.project, log
        )
        if status == NOT_STARTED:
            return NO_NODE
        return status

    def audited(self) -> Outcome | Verdict:
        context = self.context
        globs = globs_of(context, "mutation", MUTATION)
        if isinstance(globs, Verdict):
            return globs
        if globs.status:
            return told(context, "mutation", globs)
        if not globs.lines:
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
        if isinstance(status, Verdict):
            return status
        if status or not report.is_file() or not scope.is_file():
            shown(context, "mutation", log)
            return Verdict("failed")
        root = context.project
        return applied(
            context,
            "mutation",
            lambda: typescript_mutation.mutation(
                typescript_mutation.MutationRun(
                    read(root, report.as_posix()) or "",
                    read(root, scope.as_posix()) or "",
                    root,
                    FrozenList(texts(root, (self.layers,)).values()),
                ),
                exceptions_at(root),
            ),
        )


def project_stryker(context: Context) -> str:
    return next(
        (
            name
            for name in STRYKER_CONFIGS
            if Path(context.project, name).exists()
        ),
        (standard_folder(context) / "stryker.config.json").as_posix(),
    )


def mutation_run(context: Context, layers: Path) -> Verdict:
    try:
        stryker = Stryker(
            context,
            project_stryker(context),
            standard_vitest(context),
            layers.as_posix(),
        )
    except OSError as error:
        return Verdict("failed", str(error))
    report = Path(context.logs, "stryker.json")
    status = stryker.ran(log_of(context, "mutation"), ("report", report))
    if isinstance(status, Verdict):
        return status
    if status > 1 or not report.is_file():
        return Verdict("failed")
    try:
        found = reports.stryker(
            report.read_text(encoding="utf-8"), root(context)
        )
    except DecodeError as error:
        return undecoded(context, "mutation", error)
    return combined(
        context,
        "mutation",
        (Outcome(status=status, findings=found), stryker.audited()),
    )


def mutated(context: Context, _: Sequence[str]) -> Verdict:
    if not Path(context.project, STRYKER_CORE).exists():
        return NO_STRYKER
    layers = layer_map(context, "mutation", script_paths(context))
    if isinstance(layers, Verdict):
        return layers
    return mutation_run(context, layers)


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
        if not folder or directory != f"{os.path.realpath(root)}/{folder}":
            return None
        names = sorted(walked(Path(root), f"./{folder}"), key=os.fsencode)
        listing = FrozenList(fingerprinted(Path(root), name) for name in names)
    except OSError:
        return None
    found = FrozenList(line for line in listing if line is not None)
    if not names or len(found) != len(names):
        return None
    return sha256(b"".join(found)).hexdigest()


def units_of(context: Context) -> FrozenList[Unit]:
    return FrozenList((
        Unit("exceptions", "commit", "project", excepted),
        workflow(context),
        docs("doc-links", context),
        docs("glossary", context),
        mode(context),
        format_unit(context),
        Unit("lint", "commit", "project", linted, tools=LINT_TOOLS),
        *types(context),
        *unused_units(context),
        *measure_units(context),
        *test_units(context),
        Unit("mutation", "release", "project", mutated, tools=STRYKER_TOOLS),
        duplication(context, "typescript,javascript,css"),
        volume("ts,tsx,js,mjs,jsx,css"),
    ))


@dataclass(frozen=True, slots=True)
class TypeScriptGate:
    language: Language = "typescript"

    @staticmethod
    def toolchain(context: Context, /) -> str:
        return printed(("node", "--version"), context.project)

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
    def units(context: Context, /) -> FrozenList[Unit]:
        return units_of(context)


GATE = TypeScriptGate()
