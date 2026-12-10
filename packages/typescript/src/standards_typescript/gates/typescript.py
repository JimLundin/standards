from dataclasses import asdict, replace
from fnmatch import fnmatchcase
from functools import partial
from hashlib import sha256
from json import dumps
from os import fsencode, scandir
from os.path import realpath
from pathlib import Path, PurePosixPath
from sys import executable
from tempfile import mkdtemp
from typing import Final, Literal, Unpack, assert_never, final
lazy from collections.abc import Callable, Iterable, Mapping, Sequence

from checks.base import package_json
from checks.base.exceptions import MUTATION, UNUSED
from checks.base.git_index import listed, project, project_entries
from checks.base.package_json import (
    PACKAGE_MANIFEST,
    PackageManifest,
    load_package_json,
)
from checks.base.pins import PinName, Pins
from checks.base.schema import EMPTY_MAPPING, Malformed, Records
from checks.base.sides import files_of, side_of
from checks.base.values import Failed, Outcome, Passed, Reason, Skipped, Verdict
from checks.gates.judging import (
    applied,
    exceptions_at,
    read,
    readable,
    readable_texts,
    ruled,
    texts,
    told,
    undecoded,
)
from checks.gates.shared import (
    SCC,
    ConfigReads,
    Scan,
    Standard,
    accepted,
    checked_policy,
    duplication,
    files,
    into,
    repository_units,
    scanned,
    volume,
)
from checks.plan.declaration import Unit, UnreadableError
from checks.plan.suites import SUITES, SuiteDocument
from checks.plan.tools import Tool
from checks.plan.units import digest, fingerprint
from checks.plan.verdicts import FAILED, NOT_STARTED, exited
from checks.runtime import schemas
from checks.runtime.cache import cache_root
from checks.runtime.decoder import decode_json, decode_toml, optional
from checks.runtime.package import Package, Readers
from checks.runtime.process import appended, captured, invoked, kept, removed
from checks.runtime.runner import log_of
from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
from standards_runtime.records import record
from standards_runtime.results import Err, Ok, Result
lazy from checks.base.git_index import File
lazy from checks.base.schema import Wanted
lazy from checks.plan.declaration import Context, Selected
lazy from checks.runtime.schemas import Kinds

from standards_typescript.rules import (
    generated,
    knip,
    node_commands,
    policy,
    reports,
    tool_output,
    typescript_format,
    typescript_layers,
    typescript_mutation,
    typescript_reach,
    typescript_stale,
)
from standards_typescript.rules.drift import (
    CONFIG,
    TSCONFIG,
    TYPESCRIPT,
    oxlint_validate,
    typescript_drift,
    typescript_wanted,
)
from standards_typescript.rules.knip import (
    KNIP_FIELDS,
    KnipFields,
    KnipHint,
    KnipMode,
)
from standards_typescript.rules.policy import parse
from standards_typescript.rules.reports import StrykerReport, VitestReport
from standards_typescript.rules.tool_config import (
    STRYKER_FIELDS,
    OxlintRead,
    OxlintSetup,
    StrykerFields,
    StrykerSetup,
    oxlint_config,
    oxlint_inspected,
    oxlint_paths,
    stryker_config,
    stryker_config_of,
)
from standards_typescript.rules.tool_lock import ToolsLock, lock_mismatch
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
from standards_typescript.rules.typescript_stale import (
    Audit,
    KnipReport,
    LintAudit,
    LintReport,
    LintRule,
)

KINDS: Final[Kinds] = schemas.KINDS | FrozenOrderedDict((
    schemas.declared(KNIP_FIELDS, kind=KnipFields),
    schemas.declared(OXLINT_INSPECTION, kind=OxlintInspection),
    schemas.declared(OXLINT_SETTINGS, kind=OxlintConfig),
    schemas.declared(PACKAGE_MANIFEST, kind=PackageManifest),
    schemas.declared(STRYKER_FIELDS, kind=StrykerFields),
    schemas.declared(TSCONFIG, kind=TsConfig),
))
STANDARD_POLICY: Final = Standard(
    configuration=TYPESCRIPT,
    drift=typescript_drift,
    wanted=typescript_wanted,
    readers=Readers(
        parse=parse, findings=policy.findings, suppressions=policy.suppressions
    ),
)


def known(wanted: Sequence[Wanted]) -> Records:
    return schemas.known(KINDS, wanted=wanted)


def staged(want: schemas.Want) -> Records:
    return schemas.staged(KINDS, want=want)


EFFECT: Final = "npm install effect@{} && npm install -D @effect/vitest@{}"
STRYKER: Final = (
    "npm install -D @stryker-mutator/core@{} @stryker-mutator/vitest-runner@{}"
)
TOOLS: Final = f"{CONFIG}/tools"
MANIFEST: Final = package_json.MANIFEST
LOCK: Final = "package-lock.json"
STANDARD: Final = CONFIG
OWN_PARTS: Final = ("fixtures/",)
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
NO_NODE: Final = Verdict(
    status=Skipped(reason=Reason(text="node not installed", fix="install Node"))
)
NO_NPM: Final = Verdict(
    status=Skipped(
        reason=Reason(
            text="npm not installed", fix="install Node, which brings npm"
        )
    )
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


STRYKER_CONFIGS: Final = FrozenList(
    f"{name}.{extension}"
    for name in (
        "stryker.conf",
        "stryker.config",
        ".stryker.conf",
        ".stryker.config",
    )
    for extension in ("json", "js", "mjs", "cjs")
)
STRYKER_FALLBACK: Final = f"{knip.CACHE}/stryker-fallback.json"
STRYKER_CORE: Final = "node_modules/@stryker-mutator/core"
STRYKER_SCOPE: Final = "stryker-scope.config.mjs"
SHELL: Final = "shell"
KNIP_HINTS: Final = "knip-hints.config.mjs"
HINTS_SUFFIX: Final = ".hints.json"
STRYKER_TOOLS: Final = FrozenList(("STRYKER", "VITEST", "EFFECT"))
NO_STRYKER: Final = Verdict(
    status=Skipped(
        reason=Reason(
            text="@stryker-mutator/core not installed",
            fix="install it with npm install -D @stryker-mutator/core @stryker-mutator/vitest-runner",
        )
    )
)
NO_MANIFEST: Final = Verdict(
    status=Skipped(reason=Reason(text="no package.json, so nothing to mutate"))
)
NO_SCRIPTS: Final = Verdict(
    status=Skipped(reason=Reason(text="no script the Stryker config mutates"))
)
VITEST: Final = "node_modules/vitest"
VITEST_CONFIGS: Final = FrozenList(("vitest.config.*", "vite.config.*"))
VITEST_FILES: Final = FrozenList(("vitest.config.ts", "vitest.setup.ts"))
VITEST_CONFIG: Final = f"{knip.CACHE}/vitest.config.ts"
VITEST_TOOLS: Final = FrozenList(("VITEST", "EFFECT"))
NO_VITEST: Final = Verdict(
    status=Skipped(
        reason=Reason(
            text="vitest not installed",
            fix="install it with npm install -D vitest",
        )
    )
)


def manifest(package: str) -> str:
    return f"require('./node_modules/{package}/package.json')"


def installed(pin: PinName, *, script: str, install: str) -> Tool:
    return Tool(
        pin=pin, version=FrozenList(("node", "-p", script)), install=install
    )


PROJECT_TOOLS: Final = FrozenOrderedDict({
    "vitest": FrozenList((
        installed(
            "VITEST",
            script=f"{manifest('vitest')}.version",
            install="npm install -D vitest@{} @vitest/coverage-v8@{}",
        ),
    )),
    "@effect/vitest": FrozenList((
        installed(
            "EFFECT", script=f"{manifest('effect')}.version", install=EFFECT
        ),
        installed(
            "EFFECT",
            script=f"{manifest('@effect/vitest')}.version",
            install=EFFECT,
        ),
    )),
    "@stryker-mutator/core": FrozenList((
        installed(
            "STRYKER",
            script=f"{manifest('@stryker-mutator/core')}.version",
            install=STRYKER,
        ),
    )),
})


def declared_packages(project: str) -> Result[FrozenList[str], UnreadableError]:
    text = readable(project, path=package_json.MANIFEST)
    if isinstance(text, Err):
        return text
    loaded = load_package_json(
        optional(decode_json, text=text.value, schema=PackageManifest)
    )
    if isinstance(loaded, Err):
        return Ok(value=FrozenList())
    found = loaded.value
    return Ok(
        value=FrozenList((
            *(found.get("dependencies") or EMPTY_MAPPING),
            *(found.get("devDependencies") or EMPTY_MAPPING),
        ))
    )


def project_tools(project: str) -> Result[FrozenList[Tool], UnreadableError]:
    declared = declared_packages(project)
    if isinstance(declared, Err):
        return declared
    return Ok(
        value=FrozenList(
            tool
            for package, tools in PROJECT_TOOLS.items()
            if package in declared.value
            for tool in tools
        )
    )


def tools(
    _standards: str, *, project: str
) -> Result[FrozenList[Tool], Malformed]:
    found = project_tools(project)
    match found:
        case Ok(value=declared):
            return Ok(
                value=FrozenList((
                    Tool(
                        pin="NODE",
                        version=FrozenList(("node", "--version")),
                        install=(
                            "nvm install {}, or another way to put Node {}"
                            " on PATH"
                        ),
                    ),
                    *declared,
                    SCC,
                ))
            )
        case Err(error=error):
            return Err(error=Malformed(message=str(error)))
        case _:
            assert_never(found)


def tools_source(standards: str) -> Path:
    return Path(standards, TOOLS)


def unlocked(standards: str, *, pins: Pins) -> str | None:
    source = Path(standards, "tools.env")
    lock = tools_source(standards) / LOCK
    try:
        text = lock.read_text(encoding="utf-8")
    except OSError as error:
        return f"{lock}: {error}"
    decoded = decode_json(text, schema=ToolsLock)
    if isinstance(decoded, Err):
        return f"{lock}: {decoded.error.message}"
    mismatch = lock_mismatch(decoded.value, pins=pins)
    fix = (
        f"set the version in {TOOLS}/{MANIFEST} and run npm install"
        f" --package-lock-only --prefix {TOOLS}"
    )
    return mismatch and f"{lock} {mismatch} from {source}; fix: {fix}"


def tools_folder(context: Context) -> Path:
    lock = (tools_source(context.standards) / LOCK).read_bytes()
    digest = sha256(lock).hexdigest()[:16]
    return cache_root(context.environment) / "typescript-tools" / digest


def raced(folder: Path, *, error: OSError) -> None:
    if not folder.is_dir():
        raise error


def renamed(fresh: Path, *, folder: Path) -> None:
    try:
        _ = fresh.rename(folder)
    except OSError as error:
        return raced(folder, error=error)


def carried(source: Path, *, target: Path, name: str) -> None:
    _ = (target / name).write_bytes((source / name).read_bytes())


def installed_tools(context: Context, *, log: str) -> Path | Verdict:
    folder = tools_folder(context)
    if folder.is_dir():
        return folder
    npm = context.tools.locate("npm", environment=context.environment)
    if npm is None:
        return NO_NPM
    folder.parent.mkdir(parents=True, exist_ok=True)
    fresh = Path(mkdtemp(prefix=f"{folder.name}.", dir=folder.parent))
    source = tools_source(context.standards)
    try:
        carried(source, target=fresh, name=MANIFEST)
        carried(source, target=fresh, name=LOCK)
        install = (npm, "ci", "--prefix", str(fresh), "--no-audit", "--no-fund")
        if appended(
            context,
            argv=(*install, "--loglevel=error"),
            log=log,
            cwd=str(fresh),
        ):
            return Verdict(
                status=Failed(reason=Reason(text=f"npm ci of {TOOLS} failed"))
            )
        renamed(fresh, folder=folder)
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


def summed(context: Context, *, name: str) -> str:
    digest = sha256(Path(context.project, name).read_bytes()).hexdigest()
    return f"{digest}  {name}\n"


def config_key(context: Context) -> str | None:
    found = format_configs(context)
    if not found:
        return ""
    try:
        listing = "".join(summed(context, name=name) for name in found)
    except OSError:
        return None
    return sha256(listing.encode()).hexdigest()


def format_inputs(context: Context) -> str | None:
    key = config_key(context)
    if key is None:
        return None
    whole = fingerprint(files(project_entries(context.snapshot)))
    return digest((key, whole)) if key else whole


def decoded_manifests(
    found: Mapping[str, str],
) -> FrozenOrderedDict[str, Result[PackageManifest, Malformed]]:
    return FrozenOrderedDict(
        (path, decode_json(text, schema=PackageManifest))
        for path, text in found.items()
    )


def manifests_at(
    root: str, *, paths: Iterable[str]
) -> FrozenOrderedDict[str, Result[PackageManifest, Malformed]]:
    return decoded_manifests(texts(root, paths=paths))


def manifests(
    context: Context, *, listing: Sequence[File]
) -> Result[
    FrozenOrderedDict[str, Result[PackageManifest, Malformed]], UnreadableError
]:
    if not any(
        file.path == package_json.MANIFEST and file.mode in REGULAR
        for file in listing
    ):
        return Ok(value=FrozenOrderedDict())
    text = readable(context.project, path=package_json.MANIFEST)
    if isinstance(text, Err):
        return text
    manifest = optional(decode_json, text=text.value, schema=PackageManifest)
    members = typescript_format.member_manifests(listing, manifest=manifest)
    found = readable_texts(
        context.project, paths=(package_json.MANIFEST, *members)
    )
    if isinstance(found, Err):
        return found
    return Ok(value=decoded_manifests(found.value))


def formatting(context: Context) -> Result[Formatting, UnreadableError]:
    taken = context.snapshot
    if isinstance(taken, Err) or own(context) or format_configs(context):
        return Ok(value=Formatting())
    listing = files(project(taken.value))
    found = manifests(context, listing=listing)
    if isinstance(found, Err):
        return found
    return Ok(value=workspace_format(listing, manifests=found.value))


def prepared_tools(context: Context, *, check: str) -> Path | Verdict:
    if context.tools.locate("node", environment=context.environment) is None:
        return NO_NODE
    try:
        return installed_tools(context, log=log_of(context, name=check))
    except OSError as error:
        return Verdict(status=Failed(reason=Reason(text=str(error))))


def logged_lines(context: Context, *, name: str) -> FrozenList[str]:
    text = Path(context.logs, name).read_bytes().decode(errors="replace")
    return FrozenList(text.splitlines())


def failing(
    context: Context, *, check: str, output: Path, failed: bool
) -> Verdict | None:
    if not failed:
        return None
    shown(context, check=check, output=output)
    return FAILED


def completed(status: int, *, report: Path) -> int | Verdict:
    if status > 1 or not report.is_file():
        return FAILED
    return status


def read_or_empty(root: str, *, path: str) -> str:
    return read(root, path=path) or ""


def oxfmt(
    context: Context, *, tools: Path, flag: str, paths: Sequence[str]
) -> FrozenList[str]:
    config = typescript_format.config_flags(
        format_configs(context),
        standard=(standard_folder(context) / OXFMT_CONFIG).as_posix(),
    )
    return FrozenList((
        "node",
        (tools / "node_modules/oxfmt/bin/oxfmt").as_posix(),
        flag,
        "--no-error-on-unmatched-pattern",
        *config,
        *paths,
    ))


def formatted(
    context: Context, *, owners: Mapping[str, str], selected: Sequence[str]
) -> Verdict:
    paths = typescript_format.selected_paths(
        format_paths(context), owners=owners, selected=selected
    )
    if not paths:
        return Verdict(status=Passed())
    tools = prepared_tools(context, check="format")
    if isinstance(tools, Verdict):
        return tools
    status = into(
        context,
        check="format",
        name="oxfmt.txt",
        argv=oxfmt(context, tools=tools, flag="--list-different", paths=paths),
    )
    shown(context, check="format", output=Path(context.logs, "oxfmt.txt"))
    return exited(
        status,
        missing=NO_NODE,
        findings=tool_output.unformatted(
            logged_lines(context, name="oxfmt.txt")
        ),
    )


def reformatted(context: Context, **_: Unpack[Selected]) -> Verdict:
    paths = format_paths(context)
    if not paths:
        return Verdict(status=Passed())
    tools = prepared_tools(context, check="format")
    if isinstance(tools, Verdict):
        return tools
    status = into(
        context,
        check="format",
        name="oxfmt.txt",
        argv=oxfmt(context, tools=tools, flag="--write", paths=paths),
    )
    shown(context, check="format", output=Path(context.logs, "oxfmt.txt"))
    return exited(status, missing=NO_NODE)


def format_unit(context: Context) -> Unit:
    found = formatting(context)
    if isinstance(found, Err):
        return Unit(
            check="format",
            scope="project",
            run=Verdict(status=Failed(reason=Reason(text=str(found.error)))),
        )
    scoped = found.value
    return Unit(
        check="format",
        scope="packages" if scoped.scopes else "project",
        run=partial(formatted, owners=scoped.owners),
        tools=FrozenList(("OXFMT",)),
        inputs=format_inputs,
        fix=reformatted,
    )


def compiler_config(context: Context) -> Path:
    config = Path(context.logs, COMPILER)
    if config.is_file():
        return config
    root = Path(context.project).resolve().as_posix()
    base = standard_folder(context) / "tsconfig.base.json"
    line = merged(
        f"{root}/{COMPILER}",
        standard_config=base.as_posix(),
        type_roots=f"{root}/node_modules/@types",
    )
    _ = config.write_text(f"{line}\n", encoding="utf-8")
    return config


def effect_tsgo(context: Context, *, tools: Path) -> FrozenList[str]:
    return FrozenList((
        "node",
        (tools / "node_modules/@effect/tsgo/dist/effect-tsgo.cjs").as_posix(),
        f"tsc@{context.pins.TYPESCRIPT}",
        "-p",
        compiler_config(context).as_posix(),
    ))


def typed(context: Context, **_: Unpack[Selected]) -> Verdict:
    tools = prepared_tools(context, check="types")
    if isinstance(tools, Verdict):
        return tools
    status = into(
        context,
        check="types",
        name="effect-tsgo.txt",
        argv=effect_tsgo(context, tools=tools),
    )
    shown(context, check="types", output=Path(context.logs, "effect-tsgo.txt"))
    return exited(
        status,
        missing=NO_NODE,
        findings=tool_output.compiled(
            logged_lines(context, name="effect-tsgo.txt")
        ),
    )


def types(context: Context) -> FrozenList[Unit]:
    if not Path(context.project, COMPILER).is_file():
        return FrozenList()
    return FrozenList((
        Unit(
            check="types",
            scope="project",
            run=typed,
            tools=FrozenList(("TYPESCRIPT", "EFFECT_TSGO")),
        ),
    ))


def oxlint_folder(context: Context, *, tools: Path) -> Path:
    run = Path(mkdtemp(prefix="run.", dir=tools))
    source = standard_folder(context)
    _ = (run / MANIFEST).write_bytes(b'{"type": "module"}\n')
    _ = (run / OXLINT).write_bytes((source / OXLINT).read_bytes())
    for name in ("oxlint-inspection.config.mjs", "oxlint-settings.config.mjs"):
        _ = (run / name).write_bytes((source / SHELL / name).read_bytes())
    return run


@final
@record
class Oxlint:
    context: Context
    tools: Path
    run: Path
    check: str

    def argv(self, *flags: str, virtual: str, source: str) -> FrozenList[str]:
        return FrozenList((
            "node",
            (
                standard_folder(self.context) / SHELL / "oxlint-run.config.mjs"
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
        return self.argv(
            f"--config={virtual}", *flags, virtual=virtual, source=generated
        )

    def reported(
        self,
        output: Path,
        *,
        argv: Sequence[str],
        env: Mapping[str, str] | None = None,
    ) -> int:
        log = log_of(self.context, name=self.check)
        return captured(
            self.context, argv=argv, output=str(output), log=log, env=env
        )

    def printed(self, output: Path, *, argv: Sequence[str]) -> int:
        status = self.reported(output, argv=argv)
        if status:
            shown(self.context, check=self.check, output=output)
        return status


def shown(context: Context, *, check: str, output: Path) -> None:
    with Path(log_of(context, name=check)).open("ab") as written:
        _ = written.write(output.read_bytes())


def written_out(writes: Mapping[str, str]) -> None:
    for path, text in writes.items():
        _ = Path(path).write_bytes(text.encode())


def rejected(context: Context, *, inspection: Path) -> Verdict:
    if not inspection.is_file():
        return FAILED
    validated = ruled(
        context,
        check="exceptions",
        judge=lambda: oxlint_validate(
            decode_json(
                read_or_empty(context.project, path=inspection.as_posix()),
                schema=OxlintInspection,
            ),
            exceptions=exceptions_at(context.project),
        ),
    )
    return Verdict(status=Failed(), findings=validated.findings)


def resolved(oxlint: Oxlint, *, paths: Sequence[str]) -> Verdict:
    context = oxlint.context
    logs = Path(context.logs)
    inspection = logs / "oxlint.inspection.json"
    standard = (oxlint.run / OXLINT).as_posix()
    setup = OxlintSetup(
        config=Path(context.project, OXLINT).as_posix(),
        cwd=context.project,
        standard=standard,
    )
    written = oxlint_inspected(setup, inspection=inspection.as_posix())
    written_out(written.writes)
    (generated,) = written.lines
    project_config = logs / "oxlint.project.json"
    standard_config = logs / "oxlint.standard.json"
    status = oxlint.printed(
        project_config, argv=oxlint.prepared(generated, "--print-config")
    ) or oxlint.printed(
        standard_config,
        argv=oxlint.argv(
            "--print-config", "-c", standard, virtual="", source=""
        ),
    )
    if status == NOT_STARTED:
        return NO_NODE
    if status:
        return rejected(context, inspection=inspection)
    return checked_policy(
        context,
        standard=STANDARD_POLICY,
        kinds=KINDS,
        paths=paths,
        resolved=FrozenOrderedDict({
            OXLINT: project_config.as_posix(),
            f"{OXLINT}#inspection": inspection.as_posix(),
            f"{STANDARD}/{OXLINT}": standard_config.as_posix(),
        }),
    )


def project_oxlint(context: Context) -> bool:
    return not own(context) and Path(context.project, OXLINT).exists()


def oxlinted(
    context: Context, *, check: str, judge: Callable[[Oxlint], Verdict]
) -> Verdict:
    tools = prepared_tools(context, check=check)
    if isinstance(tools, Verdict):
        return tools
    try:
        run = oxlint_folder(context, tools=tools)
    except OSError as error:
        return Verdict(status=Failed(reason=Reason(text=str(error))))
    try:
        return judge(Oxlint(context=context, tools=tools, run=run, check=check))
    finally:
        removed(str(run))


def excepted(context: Context, **_: Unpack[Selected]) -> Verdict:
    paths = project_paths(context) or listed(context.snapshot, globs=("*",))
    if not project_oxlint(context):
        return checked_policy(
            context, standard=STANDARD_POLICY, kinds=KINDS, paths=paths
        )
    return oxlinted(
        context, check="exceptions", judge=partial(resolved, paths=paths)
    )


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
            config=Path(context.standards, RULES_FOLDER, SGCONFIG).as_posix(),
            files=scripts,
            names_items=True,
        ),
        Scan(
            config=tsx_config(context),
            files=FrozenList(path for path in scripts if path.endswith(".tsx")),
            names_items=False,
        ),
    ))


def layered(
    context: Context, *, scripts: Sequence[str], ui: bool = False
) -> Result[Outcome, Malformed]:
    code = typescript_layers.code(scripts)
    found = manifests_at(
        context.project, paths=typescript_layers.manifests(code)
    )
    return typescript_layers.run(code, manifests=found, ui=ui)


def layer_map(
    context: Context, *, check: str, scripts: Sequence[str]
) -> Path | Verdict:
    layers = Path(context.logs, "layers.json")
    if layers.is_file():
        return layers
    found = accepted(
        context, check=check, judge=partial(layered, context, scripts=scripts)
    )
    if isinstance(found, Verdict):
        return found
    _ = layers.write_text(
        "".join(f"{line}\n" for line in found.lines), encoding="utf-8"
    )
    return layers


def compiler_scope(oxlint: Oxlint) -> FrozenList[str] | Verdict:
    context = oxlint.context
    compiler = (*effect_tsgo(context, tools=oxlint.tools), "--pretty", "false")
    scope = FrozenOrderedDict({
        "--listFilesOnly": Path(context.logs, "compiler-files.txt"),
        "--showConfig": Path(context.logs, "compiler-resolved.json"),
    })
    for flag, output in scope.items():
        status = oxlint.reported(output, argv=(*compiler, flag))
        if status == NOT_STARTED:
            return NO_NODE
        stopped = failing(
            context, check=oxlint.check, output=output, failed=status != 0
        )
        if stopped is not None:
            return stopped
    return FrozenList(path.as_posix() for path in scope.values())


def launcher_of(context: Context, *, launch: Launch, program: str) -> str:
    launcher = Path(context.logs, "tsgolint")
    settings = Path(f"{launcher}.json")
    _ = settings.write_text(dumps(asdict(launch)), encoding="utf-8")
    _ = launcher.write_text(f"#!{program}\n", encoding="utf-8")
    launcher.chmod(0o755)
    return launcher.as_posix()


def type_aware(
    oxlint: Oxlint, *, tsgolint: str
) -> FrozenOrderedDict[str, str] | Verdict:
    context = oxlint.context
    if not Path(context.project, COMPILER).is_file():
        return FrozenOrderedDict({TSGOLINT_PATH: tsgolint})
    scripts = FrozenOrderedDict({"PATH": str(Path(executable).parent)})
    launcher = context.tools.locate(TSGOLINT, environment=scripts)
    if launcher is None:
        return Verdict(
            status=Skipped(
                reason=Reason(
                    text=f"{TSGOLINT} not installed",
                    fix=f"reinstall checks with uv sync --all-packages --project {context.standards}/checks",
                )
            )
        )
    scope = compiler_scope(oxlint)
    if isinstance(scope, Verdict):
        return scope
    included, resolved = scope
    launch = Launch(
        binary=tsgolint,
        merged=compiler_config(context).as_posix(),
        included=included,
        resolved=resolved,
    )
    return FrozenOrderedDict({
        TSGOLINT_PATH: launcher_of(context, launch=launch, program=launcher)
    })


def tsgolint_binary(oxlint: Oxlint) -> str | Verdict:
    output = Path(oxlint.context.logs, "tsgolint.path")
    argv = ("node", "-p", RESOLVE_TSGOLINT)
    done = invoked(oxlint.context, argv=argv, cwd=str(oxlint.tools))
    kept(str(output), text=done.stdout, mode="wb")
    kept(log_of(oxlint.context, name=oxlint.check), text=done.stderr)
    if done.status == NOT_STARTED:
        return NO_NODE
    if done.status:
        return Verdict(
            status=Failed(
                reason=Reason(
                    text=f"tsgolint is not installed in {oxlint.tools}"
                )
            )
        )
    return output.read_text(encoding="utf-8").strip()


def configured_oxlint(
    context: Context, *, setup: OxlintSetup, audit: bool
) -> Result[Outcome, Malformed]:
    found = texts(context.project, paths=oxlint_paths(setup))
    read = OxlintRead(
        texts=found,
        manifests=manifests_at(
            context.project, paths=typescript_layers.manifests(setup.files)
        ),
    )
    return oxlint_config(
        setup, read=read, exceptions=exceptions_at(context.project), audit=audit
    )


def lint_configs(
    context: Context, *, setup: OxlintSetup, audit: bool = False
) -> FrozenList[str] | Verdict:
    found = accepted(
        context,
        check="lint",
        judge=partial(configured_oxlint, context, setup=setup, audit=audit),
    )
    return found if isinstance(found, Verdict) else found.lines


def oxlint_outcome(report: str, *, status: int) -> Result[Outcome, Malformed]:
    return tool_output.oxlint(
        decode_json(report, schema=OxlintReport), status=status
    )


def oxlint_report(
    oxlint: Oxlint,
    *,
    name: str,
    argv: Sequence[str],
    env: Mapping[str, str] | None = None,
) -> Outcome | Verdict:
    output = Path(oxlint.context.logs, name)
    status = oxlint.reported(output, argv=argv, env=env)
    if status == NOT_STARTED:
        return NO_NODE
    found = oxlint_outcome(
        output.read_bytes().decode(errors="replace"), status=status
    )
    if isinstance(found, Err):
        shown(oxlint.context, check=oxlint.check, output=output)
        return FAILED
    return found.value


def audit_report(
    oxlint: Oxlint,
    *,
    names: tuple[str, str],
    config: str,
    scripts: Sequence[str],
    env: Mapping[str, str] | None = None,
) -> tuple[str, str] | Verdict:
    report, scope = (Path(oxlint.context.logs, name) for name in names)
    unmatched = "--no-error-on-unmatched-pattern"
    if oxlint.reported(
        scope,
        argv=oxlint.prepared(config, "--debug=files", unmatched, *scripts),
    ):
        return FAILED
    status = oxlint.reported(
        report,
        argv=oxlint.prepared(config, "--format=json", unmatched, *scripts),
        env=env,
    )
    stopped = failing(
        oxlint.context, check=oxlint.check, output=report, failed=status > 1
    )
    if stopped is not None:
        return stopped
    return report.as_posix(), scope.as_posix()


def untyped_rules(oxlint: Oxlint, *, config: str) -> str | Verdict:
    rules = Path(oxlint.context.logs, "oxlint-rules.json")
    if oxlint.printed(
        rules, argv=oxlint.prepared(config, "--rules", "--format=json")
    ):
        return FAILED
    return rules.as_posix()


@final
@record
class AuditPaths:
    main: tuple[str, str]
    imports: tuple[str, str] | None
    rules: str | None


def audit_of(root: str, *, paths: tuple[str, str]) -> Audit:
    report, scope = paths
    return Audit(
        report=decode_json(read_or_empty(root, path=report), schema=LintReport),
        scope=read_or_empty(root, path=scope),
    )


def stale_lint(
    context: Context, *, paths: AuditPaths, scripts: Sequence[str]
) -> Result[Outcome, Malformed]:
    root = context.project
    audit = LintAudit(
        main=audit_of(root, paths=paths.main),
        imports=audit_of(root, paths=paths.imports) if paths.imports else None,
        untyped_rules=optional(
            decode_json,
            text=read(root, path=paths.rules) if paths.rules else None,
            schema=list[LintRule],
        ),
    )
    return typescript_stale.lint(
        audit, files=scripts, exceptions=exceptions_at(root)
    )


def audit_globs(
    context: Context, *, check: str, family: str
) -> FrozenList[str] | Verdict:
    found = accepted(
        context,
        check=check,
        judge=lambda: Ok(
            value=Outcome(
                lines=typescript_stale.globs(
                    family, exceptions=exceptions_at(context.project)
                )
            )
        ),
    )
    return found if isinstance(found, Verdict) else found.lines


def audit_paths(
    oxlint: Oxlint,
    *,
    setup: OxlintSetup,
    configs: Sequence[str],
    scripts: Sequence[str],
    env: Mapping[str, str],
) -> AuditPaths | Verdict:
    main, *imports = configs
    reported = audit_report(
        oxlint,
        names=("oxlint-audit.json", "oxlint-audit-files"),
        config=main,
        scripts=scripts,
        env=env,
    )
    if isinstance(reported, Verdict):
        return reported
    imported = next(
        (
            audit_report(
                oxlint,
                names=(
                    "oxlint-audit-imports.json",
                    "oxlint-audit-import-files",
                ),
                config=config,
                scripts=scripts,
            )
            for config in imports[:1]
        ),
        None,
    )
    if isinstance(imported, Verdict):
        return imported
    rules = untyped_rules(oxlint, config=main) if setup.untyped else None
    if isinstance(rules, Verdict):
        return rules
    return AuditPaths(main=reported, imports=imported, rules=rules)


def audited(
    oxlint: Oxlint,
    *,
    setup: OxlintSetup,
    scripts: Sequence[str],
    env: Mapping[str, str],
) -> Outcome | Verdict:
    context = oxlint.context
    globs = audit_globs(context, check="lint", family="lint")
    if isinstance(globs, Verdict):
        return globs
    if not globs:
        return Outcome()
    configs = lint_configs(context, setup=setup, audit=True)
    if isinstance(configs, Verdict):
        return configs
    paths = audit_paths(
        oxlint, setup=setup, configs=configs, scripts=scripts, env=env
    )
    if isinstance(paths, Verdict):
        return paths
    return applied(
        context,
        check="lint",
        judge=partial(stale_lint, context, paths=paths, scripts=scripts),
    )


def lint_run(oxlint: Oxlint, *, scripts: Sequence[str]) -> Verdict:
    context = oxlint.context
    tsgolint = tsgolint_binary(oxlint)
    if isinstance(tsgolint, Verdict):
        return tsgolint
    typed = Path(context.project, COMPILER).is_file()
    folder = Path(context.project) if project_oxlint(context) else oxlint.run
    setup = OxlintSetup(
        config=(folder / OXLINT).as_posix(),
        cwd=context.project,
        standard=(oxlint.run / OXLINT).as_posix(),
        files=FrozenList(scripts),
        untyped=not typed,
    )
    configs = lint_configs(context, setup=setup)
    if isinstance(configs, Verdict):
        return configs
    env = type_aware(oxlint, tsgolint=tsgolint)
    if isinstance(env, Verdict):
        return env
    main, *imports = configs
    parts = (
        oxlint_report(
            oxlint,
            name="oxlint.json",
            argv=oxlint.prepared(main, "--format=json", *scripts),
            env=env,
        ),
        *(
            oxlint_report(
                oxlint,
                name="oxlint-imports.json",
                argv=oxlint.prepared(
                    config,
                    "--format=json",
                    "--no-error-on-unmatched-pattern",
                    *scripts,
                ),
            )
            for config in imports[:1]
        ),
        audited(oxlint, setup=setup, scripts=scripts, env=env),
    )
    return combined(context, check="lint", parts=parts)


def joined_outcomes(outcomes: Sequence[Outcome]) -> Outcome:
    return Outcome(
        lines=FrozenList(line for part in outcomes for line in part.lines),
        status=max((0, *(part.status for part in outcomes))),
        findings=FrozenList(
            finding for part in outcomes for finding in part.findings
        ),
    )


def combined(
    context: Context, *, check: str, parts: Sequence[Outcome | Verdict]
) -> Verdict:
    verdicts = FrozenList(part for part in parts if isinstance(part, Verdict))
    skipped = next(
        (part for part in verdicts if isinstance(part.status, Skipped)), None
    )
    if skipped is not None:
        return skipped
    outcomes = FrozenList(part for part in parts if isinstance(part, Outcome))
    joined = told(context, check=check, outcome=joined_outcomes(outcomes))
    failed = next(iter(verdicts), None)
    if failed is not None:
        return replace(failed, findings=joined.findings)
    return joined


def linted(context: Context, **_: Unpack[Selected]) -> Verdict:
    scripts = script_paths(context)
    if not scripts:
        return Verdict(status=Passed())
    return oxlinted(
        context, check="lint", judge=partial(lint_run, scripts=scripts)
    )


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


def knip_written(
    setup: knip.KnipSetup, *, root: str
) -> Result[Outcome, Malformed]:
    found = texts(root, paths=knip.FILES)
    return knip.run(
        setup,
        texts=found,
        exceptions=exceptions_at(root),
        records=staged(partial(knip.wanted, found)),
    )


def knip_outcome(report: str, *, status: int) -> Result[Outcome, Malformed]:
    found = tool_output.knip(decode_json(report, schema=KnipJson))
    if isinstance(found, Err):
        return found
    return Ok(value=Outcome(status=status, findings=found.value))


@final
@record
class Knip:
    context: Context
    tools: Path
    check: str

    def configured(self, mode: KnipMode, *, audit: bool) -> str | Verdict:
        try:
            fallbacks = stryker_fallback(self.context)
        except OSError as error:
            return Verdict(status=Failed(reason=Reason(text=str(error))))
        setup = knip.KnipSetup(mode=mode, fallbacks=fallbacks, audit=audit)
        root = self.context.project
        found = applied(
            self.context,
            check=self.check,
            judge=partial(knip_written, setup, root=root),
        )
        if isinstance(found, Verdict):
            return found
        (config,) = found.lines
        return config

    def ran(
        self,
        report: Path,
        *,
        mode: KnipMode,
        flags: Sequence[str],
        audit: bool = False,
    ) -> int | Verdict:
        config = self.configured(mode, audit=audit)
        if isinstance(config, Verdict):
            return config
        report.unlink(missing_ok=True)
        printed = report.with_suffix(".txt")
        printed.unlink(missing_ok=True)
        hints = report.with_suffix(HINTS_SUFFIX)
        hints.unlink(missing_ok=True)
        reporter = (standard_folder(self.context) / KNIP_HINTS).as_posix()
        status = appended(
            self.context,
            argv=(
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
            log=str(printed),
        )
        if status == NOT_STARTED:
            return NO_NODE
        shown(self.context, check=self.check, output=printed)
        return completed(status, report=report)

    def reported(
        self, name: str, *, mode: KnipMode, flags: Sequence[str]
    ) -> Outcome | Verdict:
        report = Path(self.context.logs, f"{name}.json")
        status = self.ran(
            report, mode=mode, flags=("--reporter", "symbols", *flags)
        )
        if isinstance(status, Verdict):
            return status
        found = knip_outcome(report.read_text(encoding="utf-8"), status=status)
        if isinstance(found, Err):
            return undecoded(self.context, check=self.check, error=found.error)
        return found.value

    def audited(self) -> Outcome | Verdict:
        globs = audit_globs(self.context, check=self.check, family=UNUSED)
        if isinstance(globs, Verdict):
            return globs
        if not globs:
            return Outcome()
        audits: FrozenOrderedDict[Path, tuple[KnipMode, FrozenList[str]]] = (
            FrozenOrderedDict({
                Path(self.context.logs, "knip-audit.json"): (
                    "production",
                    FrozenList(("--production",)),
                ),
                Path(self.context.logs, "knip-tests-audit.json"): (
                    "tests",
                    FrozenList(),
                ),
            })
        )
        for report, (config, flags) in audits.items():
            status = self.ran(
                report,
                mode=config,
                flags=(*flags, "--no-exit-code"),
                audit=True,
            )
            if isinstance(status, Verdict):
                return status
        root = self.context.project
        return applied(
            self.context,
            check=self.check,
            judge=lambda: typescript_stale.knip(
                FrozenList(
                    decode_json(
                        read_or_empty(root, path=report.as_posix()),
                        schema=KnipReport,
                    )
                    for report in audits
                ),
                exceptions=exceptions_at(root),
            ),
        )


def unused(context: Context, **_: Unpack[Selected]) -> Verdict:
    tools = prepared_tools(context, check="unused")
    if isinstance(tools, Verdict):
        return tools
    found = Knip(context=context, tools=tools, check="unused").reported(
        "knip", mode="production", flags=("--production",)
    )
    return combined(context, check="unused", parts=(found,))


def unused_tests(context: Context, **_: Unpack[Selected]) -> Verdict:
    tools = prepared_tools(context, check="unused-tests")
    if isinstance(tools, Verdict):
        return tools
    run = Knip(context=context, tools=tools, check="unused-tests")
    found = run.reported("knip-tests", mode="tests", flags=())
    if isinstance(found, Verdict):
        return found
    hints = Path(context.logs, f"knip-tests{HINTS_SUFFIX}").as_posix()
    root = context.project
    return combined(
        context,
        check="unused-tests",
        parts=(
            found,
            applied(
                context,
                check="unused-tests",
                judge=lambda: knip.stale(
                    decode_json(
                        read_or_empty(root, path=hints), schema=list[KnipHint]
                    ),
                    exceptions=exceptions_at(root),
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
        Unit(check="unused", scope="project", run=unused, tools=knip_tools),
        Unit(
            check="unused-tests",
            scope="project",
            run=unused_tests,
            tools=knip_tools,
        ),
    ))


def root(context: Context) -> str:
    return Path(context.project).resolve().as_posix()


def standard_vitest(context: Context) -> str:
    folder = Path(context.project)
    if any(next(folder.glob(glob), None) for glob in VITEST_CONFIGS):
        return ""
    cache = folder / knip.CACHE
    cache.mkdir(parents=True, exist_ok=True)
    for name in VITEST_FILES:
        source = standard_folder(context) / name
        _ = (cache / name).write_bytes(source.read_bytes())
    return VITEST_CONFIG


def vitested(context: Context, *, check: str, **_: Unpack[Selected]) -> Verdict:
    if not Path(context.project, VITEST).exists():
        return NO_VITEST
    try:
        config = standard_vitest(context)
    except OSError as error:
        return Verdict(status=Failed(reason=Reason(text=str(error))))
    report = Path(context.logs, f"{check}.json")
    report.unlink(missing_ok=True)
    status = appended(
        context,
        argv=(
            *node_commands.vitest_argv(config, report=report.as_posix()),
            f"--maxWorkers={context.jobs}",
        ),
        log=log_of(context, name=check),
    )
    if status == NOT_STARTED:
        return NO_NODE
    found = reports.vitest_report(
        optional(
            decode_json,
            text=read(context.project, path=report.as_posix()),
            schema=VitestReport,
        ),
        root=root(context),
    )
    if isinstance(found, Err):
        return undecoded(context, check=check, error=found.error)
    return exited(status, missing=NO_NODE, findings=found.value)


def test_units(context: Context) -> FrozenList[Unit]:
    if not Path(context.project, MANIFEST).is_file():
        return FrozenList()
    return FrozenList((
        Unit(
            check="test",
            scope="project",
            run=partial(vitested, check="test"),
            tools=VITEST_TOOLS,
            parallel=True,
        ),
    ))


def layer_maps_at(
    root: str, *, paths: Iterable[str]
) -> FrozenOrderedDict[str, Result[Sequence[Mapped], Malformed]]:
    return FrozenOrderedDict(
        (path, decode_json(text, schema=Sequence[Mapped]))
        for path, text in texts(root, paths=paths).items()
    )


@final
@record
class Stryker:
    context: Context
    config: str
    vitest: str
    layers: str
    skipped: FrozenList[str]

    def configured(
        self, report: tuple[Literal["audit", "report"], str]
    ) -> str | Verdict:
        root = self.context.project
        found = accepted(
            self.context,
            check="mutation",
            judge=lambda: stryker_config(
                StrykerSetup(
                    config=self.config,
                    vitest=self.vitest,
                    cwd=root,
                    layer_maps=layer_maps_at(root, paths=(self.layers,)),
                    skipped=self.skipped,
                ),
                report=report,
                exceptions=exceptions_at(root),
            ),
        )
        if isinstance(found, Verdict):
            return found
        (written,) = found.lines
        return written

    def ran(
        self,
        log: str,
        *flags: str,
        report: tuple[Literal["audit", "report"], Path],
    ) -> int | Verdict:
        kind, path = report
        path.unlink(missing_ok=True)
        config = self.configured((kind, path.as_posix()))
        if isinstance(config, Verdict):
            return config
        status = appended(
            self.context,
            argv=(
                *node_commands.stryker_argv(config, flags=flags),
                "--concurrency",
                str(self.context.jobs),
            ),
            log=log,
        )
        return NO_NODE if status == NOT_STARTED else status

    def audited(self) -> Outcome | Verdict:
        context = self.context
        globs = audit_globs(context, check="mutation", family=MUTATION)
        if isinstance(globs, Verdict):
            return globs
        if not globs:
            return Outcome()
        report = Path(context.logs, "stryker-audit.json")
        scope = Path(f"{report}.files.json")
        scope.unlink(missing_ok=True)
        source = standard_folder(context) / SHELL / STRYKER_SCOPE
        _ = Path(context.project, knip.CACHE, STRYKER_SCOPE).write_bytes(
            source.read_bytes()
        )
        log = Path(context.logs, "stryker-audit.log")
        status = self.ran(
            str(log),
            "--logLevel",
            "info",
            "--fileLogLevel",
            "off",
            report=("audit", report),
        )
        if isinstance(status, Verdict):
            return status
        stopped = failing(
            context,
            check="mutation",
            output=log,
            failed=status != 0 or not all_files((report, scope)),
        )
        if stopped is not None:
            return stopped
        root = context.project
        return applied(
            context,
            check="mutation",
            judge=lambda: typescript_mutation.mutation(
                typescript_mutation.MutationRun(
                    report=decode_json(
                        read_or_empty(root, path=report.as_posix()),
                        schema=typescript_mutation.MutationReport,
                    ),
                    scope=decode_json(
                        read_or_empty(root, path=scope.as_posix()),
                        schema=list[str],
                    ),
                    cwd=root,
                    layer_maps=FrozenList(
                        layer_maps_at(root, paths=(self.layers,)).values()
                    ),
                    files=self.skipped,
                ),
                exceptions=exceptions_at(root),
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
    *,
    layers: Path,
    sources: Sequence[str],
    selected: Sequence[str],
) -> Verdict:
    try:
        stryker = Stryker(
            context=context,
            config=project_stryker(context),
            vitest=standard_vitest(context),
            layers=layers.as_posix(),
            skipped=typescript_mutation.skipped(sources, selected=selected),
        )
    except OSError as error:
        return Verdict(status=Failed(reason=Reason(text=str(error))))
    report = Path(context.logs, "stryker.json")
    ran = stryker.ran(
        log_of(context, name="mutation"), report=("report", report)
    )
    if isinstance(ran, Verdict):
        return ran
    status = completed(ran, report=report)
    if isinstance(status, Verdict):
        return status
    checked = decode_json(
        report.read_text(encoding="utf-8"), schema=StrykerReport
    )
    if isinstance(checked, Err):
        return undecoded(context, check="mutation", error=checked.error)
    found = reports.stryker(checked.value, root=root(context))
    scores = reports.stryker_scores(checked.value, root=root(context))
    audit = stryker.audited()
    verdict = combined(
        context,
        check="mutation",
        parts=(
            typescript_mutation.scored(scores, survivors=found, status=status),
            audit,
        ),
    )
    if isinstance(audit, Verdict):
        return verdict
    return typescript_mutation.credit(
        verdict,
        scores=scores,
        found=found,
        audited=audit.findings,
        selected=selected,
    )


def mutated(
    context: Context, *, sources: Sequence[str], selected: Sequence[str]
) -> Verdict:
    if not Path(context.project, STRYKER_CORE).exists():
        return NO_STRYKER
    layers = layer_map(context, check="mutation", scripts=script_paths(context))
    if isinstance(layers, Verdict):
        return layers
    return mutation_run(
        context, layers=layers, sources=sources, selected=selected
    )


def mutate_globs(
    context: Context, *, config: str
) -> Result[FrozenList[str], Malformed]:
    found = stryker_config_of(
        optional(
            decode_json,
            text=read(context.project, path=config),
            schema=StrykerFields,
        ),
        path=config,
    )
    if isinstance(found, Err):
        return found
    return Ok(value=found.value.mutate)


def mutable(context: Context) -> Result[FrozenList[str], Malformed]:
    kept = project_stryker(context)
    standard = (standard_folder(context) / "stryker.config.json").as_posix()
    own = (
        mutate_globs(context, config=kept)
        if kept.endswith(".json")
        else Ok(value=FrozenList[str]())
    )
    if isinstance(own, Err):
        return own
    globs = own if own.value else mutate_globs(context, config=standard)
    if isinstance(globs, Err):
        return globs
    return Ok(
        value=typescript_mutation.mutable(
            script_paths(context), globs=globs.value
        )
    )


def mutation_reach(
    context: Context, *, sources: Sequence[str]
) -> FrozenOrderedDict[str, FrozenList[str]] | None:
    snapshot = context.snapshot
    if isinstance(snapshot, Err):
        return None
    read_manifests = manifests(context, listing=files(project(snapshot.value)))
    if isinstance(read_manifests, Err):
        return None
    scripts = script_paths(context)
    found = typescript_reach.reached(
        texts(context.project, paths=scripts),
        manifests=read_manifests.value,
        sources=sources,
        tests=FrozenList(path for path in scripts if side_of(path) == "tests"),
    )
    return found.value if isinstance(found, Ok) else None


def mutation_units(context: Context) -> FrozenList[Unit]:
    found = mutable(context)
    if isinstance(found, Err):
        failed = Verdict(status=Failed(reason=Reason(text=found.error.message)))
        return FrozenList((
            Unit(check="mutation", scope="modules", run=failed),
        ))
    sources = found.value
    if not sources:
        return FrozenList((
            Unit(check="mutation", scope="modules", run=NO_SCRIPTS),
        ))
    return FrozenList((
        Unit(
            check="mutation",
            scope="modules",
            run=partial(mutated, sources=sources)
            if Path(context.project, MANIFEST).is_file()
            else NO_MANIFEST,
            tools=STRYKER_TOOLS,
            packages=sources,
            reached=partial(mutation_reach, sources=sources),
            parallel=True,
        ),
    ))


def walked(root: Path, *, folder: str) -> FrozenList[str]:
    with scandir(root / folder) as found:
        entries = FrozenList(found)
    return FrozenList(
        name
        for entry in entries
        for name in (
            walked(root, folder=f"{folder}/{entry.name}")
            if entry.is_dir(follow_symlinks=False)
            else (f"{folder}/{entry.name}",)
        )
    )


def fingerprinted(root: Path, *, name: str) -> bytes | None:
    path = root / name
    if path.is_symlink() or not path.is_file():
        return None
    digest = sha256(path.read_bytes()).hexdigest()
    return f"{digest}  ".encode() + fsencode(name) + b"\0"


def generated_key(root: str, *, given: str) -> str | None:
    folder = given.removesuffix("/")
    try:
        directory = realpath(Path(root, folder), strict=True)
        if not generated.inside(
            folder, directory=directory, root=realpath(root)
        ):
            return None
        names = sorted(walked(Path(root), folder=f"./{folder}"), key=fsencode)
        listing = FrozenList(
            fingerprinted(Path(root), name=name) for name in names
        )
    except OSError:
        return None
    return generated.listing_key(listing)


def toolchain(context: Context) -> str:
    return f"v{context.pins.NODE}"


def workspace_packages(context: Context) -> FrozenOrderedDict[str, str]:
    found = formatting(context)
    if isinstance(found, Err):
        return FrozenOrderedDict()
    return found.value.scopes


def generated_inputs(context: Context) -> str | None:
    match optional(
        decode_toml,
        text=read(context.project, path=SUITES),
        schema=SuiteDocument,
    ):
        case Ok(value={"generated": str() as given}) if given:
            return generated_key(context.project, given=given)
        case _:
            return ""


def units(context: Context) -> FrozenList[Unit]:
    return FrozenList((
        *repository_units(
            context,
            policy=excepted,
            scan=partial(scanned, scans=rule_scans),
            rules=files_of("typescript").files,
            reads=READS,
        ),
        format_unit(context),
        Unit(check="lint", scope="project", run=linted, tools=LINT_TOOLS),
        *types(context),
        *unused_units(context),
        *test_units(context),
        *mutation_units(context),
        duplication(context, formats="typescript,javascript,css"),
        volume("ts,tsx,js,mjs,jsx,css"),
    ))


READS: Final = ConfigReads(
    exceptions=FrozenList((f"{CONFIG}/rules/rules/**",)),
    rules=FrozenList((f"{CONFIG}/rules/**",)),
)
LANGUAGE: Final = Package(
    language="typescript",
    tools=tools,
    units=units,
    toolchain=toolchain,
    packages=workspace_packages,
    generated=generated_inputs,
    unready=unlocked,
    config=READS.rules,
)
