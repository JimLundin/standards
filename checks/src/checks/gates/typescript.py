import os
import re
import tempfile
from dataclasses import dataclass
from functools import partial
from hashlib import sha256
from pathlib import Path, PurePosixPath
from typing import TypedDict
lazy from collections.abc import Mapping, Sequence

from ordered import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.base.decoding import DecodeError, decode_json
from checks.base.git_index import project
from checks.base.package_json import MANIFEST as PACKAGE
from checks.base.values import Finding, Inputs, required
from checks.gates.shared import (
    SCC,
    checked_policy,
    docs,
    duplication,
    files,
    listed,
    mode,
    read,
    ruled,
    volume,
    workflow,
)
from checks.plan import units
from checks.plan.declaration import Unit, Verdict
from checks.plan.tools import Tool
from checks.rules.repository.policy import oxlint_validate
from checks.rules.repository.tool_config import oxlint_config, with_named
from checks.rules.typescript import typescript_format
from checks.rules.typescript.tsgolint import merged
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
)
from checks.runtime.runner import log_of
lazy from checks.base.git_index import File
lazy from checks.base.sides import Language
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
SCOPED = FrozenList(("--typescript-format",))
COMPILER = "tsconfig.json"
OXLINT = "oxlint.config.ts"
OXFMT_CONFIG = ".oxfmtrc.json"
NO_NODE = Verdict("skipped", "node not installed", "install Node")
UNFORMATTED = re.compile(r"(?P<path>\S.*) \(\d[^)]*\)")
COMPILED = re.compile(
    r"(?:(?P<path>.+)\((?P<line>\d+),\d+\): )?error (?P<rule>TS\d+): (?P<message>.*)"
)


class LockedPackage(TypedDict, total=False):
    version: str
    dependencies: Mapping[str, str]


class ToolsLock(TypedDict):
    packages: Mapping[str, LockedPackage]


def manifest(package: str) -> str:
    return f"require('./node_modules/{package}/package.json')"


def installed(pin: str, script: str, install: str, tier: Tier) -> Tool:
    return Tool(pin, FrozenList(("node", "-p", script)), install, tier)


def tools(standards: str) -> FrozenList[Tool]:
    measure = f"{standards}/typescript/measure"
    return FrozenList((
        Tool(
            "NODE",
            FrozenList(("node", "--version")),
            "nvm install {}, or another way to put Node {} on PATH",
        ),
        Tool(
            "TS_MEASURE",
            FrozenList(("typescript-measure", "--version")),
            f"npm ci --prefix {measure} && npm install -g {measure}",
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
    return units.format_inputs(SCOPED, listing, Inputs(texts))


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
    arguments = (
        f"{root}/{COMPILER}",
        base.as_posix(),
        f"{root}/node_modules/@types",
    )
    (line,) = merged(arguments, Inputs()).lines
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


def typed(context: Context, _: Sequence[str]) -> Verdict:
    tools = prepared_tools(context, "types")
    if isinstance(tools, Verdict):
        return tools
    status = into(
        context,
        "types",
        "effect-tsgo.txt",
        (
            "node",
            (
                tools / "node_modules/@effect/tsgo/dist/effect-tsgo.cjs"
            ).as_posix(),
            f"tsc@{required(context.pins, 'TYPESCRIPT')}",
            "-p",
            compiler_config(context).as_posix(),
        ),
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

    def printed(self, output: Path, argv: Sequence[str]) -> int:
        log = log_of(self.context, "exceptions")
        status = captured(argv, self.context.project, str(output), log)
        if status:
            with Path(log).open("ab") as written:
                _ = written.write(output.read_bytes())
        return status


def resolved(oxlint: Oxlint, paths: Sequence[str]) -> Verdict:
    context = oxlint.context
    logs = Path(context.logs)
    inspection = logs / "oxlint.inspection.json"
    standard = (oxlint.run / OXLINT).as_posix()
    written = oxlint_config(
        (
            f"--inspection={inspection.as_posix()}",
            f"--standard={standard}",
            Path(context.project, OXLINT).as_posix(),
        ),
        Inputs(cwd=context.project),
    )
    for path, text in written.writes.items():
        _ = Path(path).write_bytes(text.encode())
    (generated,) = written.lines
    root = Path(context.project).resolve()
    virtual = (root / f".standards-{oxlint.run.name}.config.mjs").as_posix()
    project_config = logs / "oxlint.project.json"
    standard_config = logs / "oxlint.standard.json"
    status = oxlint.printed(
        project_config,
        oxlint.argv(
            virtual, generated, f"--config={virtual}", "--print-config"
        ),
    ) or oxlint.printed(
        standard_config, oxlint.argv("", "", "--print-config", "-c", standard)
    )
    if status == NOT_STARTED:
        return NO_NODE
    if status and inspection.is_file():
        validated = ruled(
            context,
            "exceptions",
            (with_named, oxlint_validate),
            (inspection.as_posix(),),
            Inputs(cwd=context.project),
        )
        return Verdict("failed", findings=validated.findings)
    if status:
        return Verdict("failed")
    return checked_policy(
        context,
        "typescript",
        paths,
        (
            f"--resolved={OXLINT}={project_config.as_posix()}",
            f"--resolved={OXLINT}#inspection={inspection.as_posix()}",
            f"--resolved={STANDARD}/{OXLINT}={standard_config.as_posix()}",
        ),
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
        return resolved(Oxlint(context, tools, run), paths)
    finally:
        removed(str(run))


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
        *types(context),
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
