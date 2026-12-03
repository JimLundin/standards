import hashlib
import json
import re
from dataclasses import dataclass, field
lazy from collections.abc import Container, Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.core import suites, typescript_format
from checks.core.cargo import (
    CargoMetadata,
    Package,
    dependencies,
    metadata_at,
    metadata_document,
    owned,
    relative,
    workspace,
)
from checks.core.exceptions import (
    EXCEPTIONS,
    EXCEPTIONS_FILE,
    exceptions_in,
    mixed_unused,
    named,
)
from checks.core.git_index import File, listing
from checks.core.package_json import (
    MANIFEST,
    PACKAGE_MANIFEST,
    manifest_document,
)
from checks.core.schema import JSONC_TABLE, JsonValue
from checks.core.sides import OTHER, SIDES, Side, language_of, side_of
from checks.core.values import (
    Document,
    Inputs,
    Malformed,
    Outcome,
    Request,
    decoded,
    matches,
    operands,
    option,
    options,
    recorded,
    required,
    sought,
    text,
)
lazy from checks.core.shell_data import UnitRecord

VERSION = "1"
PROJECT = "."
SOURCE_CANDIDATE = "@sources"
SHA1_OBJECT_NAME_LENGTH = 40
PIN = re.compile(r"^([A-Z_]+)=(.*)$", re.MULTILINE)
READ_BY_NO_CHECK = FrozenList((
    "**/*.md",
    "docs/**",
    "**/LICENSE*",
    "**/COPYING*",
    ".github/**",
))
RUST_SUITE_SCOPED = FrozenOrderedSet(("format", "shell-share"))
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
    suites.SUITES,
))


@dataclass(frozen=True, slots=True)
class Context:
    language: str
    standards: str
    toolchain: str
    tools: Mapping[str, str] = field(
        default_factory=FrozenOrderedDict[str, str]
    )
    input_key: str = ""


def digest(fields: Sequence[str]) -> str:
    return hashlib.sha256(json.dumps([VERSION, *fields]).encode()).hexdigest()


def key(context: Context, check: str, scope: str, inputs: str) -> str:
    tool = FrozenList(
        version for name, version in context.tools.items() if name == check
    )
    fields = (context.language, check, scope, context.standards)
    extra = (context.input_key,) if context.input_key else ()
    return digest((*fields, context.toolchain, *tool, inputs, *extra))[
        :SHA1_OBJECT_NAME_LENGTH
    ]


def fingerprint(files: Sequence[File]) -> str:
    return digest(FrozenList(f"{file.blob} {file.path}" for file in files))


def any_match(file: str, globs: Sequence[str]) -> bool:
    return any(matches(file, glob) for glob in globs)


def read_by_globs(files: Sequence[File], globs: Sequence[str]) -> str:
    return fingerprint(
        FrozenList(file for file in files if any_match(file.path, globs))
    )


def package_inputs(
    files: Sequence[File],
    packages: Sequence[Package],
    suite_owned: Container[str],
) -> FrozenOrderedDict[str, str]:
    owners = FrozenOrderedDict(
        (file.path, owned(file.path, packages)) for file in files
    )
    grouped = FrozenOrderedDict(
        (
            name,
            FrozenList(
                file for file in files if required(owners, file.path) == name
            ),
        )
        for name in ("", *(package.name for package in packages))
    )
    common = fingerprint(
        FrozenList(
            file
            for file in required(grouped, "")
            if not any_match(file.path, READ_BY_NO_CHECK)
            and file.path not in suite_owned
        )
    )
    return FrozenOrderedDict(
        (
            package.name,
            digest((
                common,
                *(
                    fingerprint(required(grouped, name))
                    for name in dependencies(
                        FrozenOrderedSet((package.name,)), packages
                    )
                ),
            )),
        )
        for package in packages
    )


def unresolved_rust_input(
    file: File,
    targets: Container[str],
    packages: Sequence[Package],
    shared: Sequence[str],
) -> bool:
    return file.mode not in {"100644", "100755"} and (
        file.mode != "120000"
        or file.path in targets
        or bool(owned(file.path, packages))
        or any_match(file.path, RUST_INPUTS)
        or any_match(file.path, shared)
        or not any_match(file.path, READ_BY_NO_CHECK)
    )


def rust_suite_files(
    files: Sequence[File],
    metadata: CargoMetadata,
    packages: Sequence[Package],
    globs: Sequence[str],
    shared: Sequence[str],
) -> FrozenOrderedSet[str]:
    if not globs or not metadata.packages or not metadata.root:
        return FrozenOrderedSet()
    listed = FrozenOrderedSet(file.path for file in files)
    targets = FrozenOrderedSet(
        relative(target.source, metadata.root) if target.source else ""
        for package in metadata.packages
        for target in package.targets
    )
    if targets - listed or any(
        unresolved_rust_input(file, targets, packages, shared) for file in files
    ):
        return FrozenOrderedSet()
    return FrozenOrderedSet(
        file.path
        for file in files
        if any_match(file.path, globs)
        and file.path not in targets
        and not any_match(file.path, RUST_INPUTS)
        and not any_match(file.path, shared)
    )


def pins_of(text: str) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(PIN.findall(text))


def suite_inputs(
    triggers: Sequence[suites.Trigger],
    suite_owned: Sequence[str],
    files: Sequence[File],
    packages: Mapping[str, str],
    tools: Sequence[str],
) -> str:
    if any(not trigger.paths and not trigger.packages for trigger in triggers):
        return digest((fingerprint(files), *tools))
    globs = FrozenList((
        *suite_owned,
        *(glob for trigger in triggers for glob in trigger.paths),
    ))
    named = FrozenList(
        name for trigger in triggers for name in trigger.packages
    )
    return digest((
        read_by_globs(files, globs),
        *(required(packages, name) for name in named),
        *tools,
    ))


def project_inputs(
    files: Sequence[File], side: Side | None, shared: Sequence[str]
) -> str:
    excluded = OTHER.get(side) if side else None
    return fingerprint(
        FrozenList(
            file
            for file in files
            if excluded is None
            or side_of(file.path) != excluded
            or any_match(file.path, shared)
        )
    )


def source_candidate_inputs(files: Sequence[File]) -> str:
    return digest(
        FrozenList(
            file.mode + " " + file.path
            if language_of(file.path) == "typescript"
            and side_of(file.path) == "tests"
            else file.blob + " " + file.path
            for file in files
        )
    )


def module_records(
    arguments: Sequence[str], context: Context, files: Sequence[File]
) -> FrozenList[UnitRecord]:
    modules = FrozenList(
        file
        for file in files
        if language_of(file.path) == context.language
        and side_of(file.path) == "sources"
    )
    shared = fingerprint(
        FrozenList(
            file
            for file in files
            if file not in modules
            and not any_match(file.path, READ_BY_NO_CHECK)
        )
    )
    return FrozenList(
        (
            "unit",
            check,
            module.path,
            key(context, check, module.path, digest((shared, module.blob))),
        )
        for check in checks_of(arguments, "--module=")
        for module in modules
    )


def paths_of(
    arguments: Sequence[str],
) -> FrozenOrderedDict[str, FrozenList[str]]:
    return FrozenOrderedDict(
        (check, FrozenList(globs.split(",")))
        for check, _, globs in (
            value.partition("=") for value in options(arguments, "--paths=")
        )
    )


@dataclass(frozen=True, slots=True)
class Sides:
    sides: FrozenOrderedDict[str, Side]
    problems: FrozenList[str]


def parsed_side(value: str) -> tuple[str, Side | None]:
    check, _, side = value.partition("=")
    return check, SIDES.get(side)


def side_problem(value: str, projects: Sequence[str]) -> str:
    option = f"--side={value}"
    check, _, side = value.partition("=")
    if side not in SIDES:
        return (
            f"{option}: unknown side `{side}`; fix: name `sources` or `tests`"
        )
    return outside_project(option, check, projects, "the side")


def outside_project(
    option: str, check: str, projects: Sequence[str], what: str
) -> str:
    if check in projects:
        return ""
    return (
        f"{option}: `{check}` is not a check of --project; fix: add it to"
        f" --project, or remove {what}"
    )


def paths_problems(arguments: Sequence[str]) -> FrozenList[str]:
    projects = checks_of(arguments, "--project=")
    return FrozenList(
        problem
        for value in options(arguments, "--paths=")
        for check, _, _ in (value.partition("="),)
        if (
            problem := outside_project(
                f"--paths={value}", check, projects, "the paths"
            )
        )
    )


def sides_of(arguments: Sequence[str]) -> Sides:
    projects = checks_of(arguments, "--project=")
    values = options(arguments, "--side=")
    sides: FrozenOrderedDict[str, Side] = FrozenOrderedDict({
        check: side
        for check, side in map(parsed_side, values)
        if side and check in projects
    })
    return Sides(
        sides,
        FrozenList(
            problem
            for value in values
            if (problem := side_problem(value, projects))
        ),
    )


def checks_of(arguments: Sequence[str], prefix: str) -> FrozenList[str]:
    return FrozenList(
        check
        for value in options(arguments, prefix)
        for check in value.split(",")
        if check
    )


@dataclass(frozen=True, slots=True)
class Formatting:
    scopes: FrozenOrderedDict[str, str] = field(
        default_factory=FrozenOrderedDict
    )
    owners: FrozenOrderedDict[str, str] = field(
        default_factory=FrozenOrderedDict
    )


def format_scoping(arguments: Sequence[str]) -> bool:
    return "--typescript-format" in arguments and not option(
        arguments, "--format-config-key="
    )


def format_inputs(
    arguments: Sequence[str], files: Sequence[File], inputs: Inputs
) -> Formatting:
    if not format_scoping(arguments):
        return Formatting()
    scopes = typescript_format.scopes(files, inputs)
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
    common = fingerprint(
        FrozenList(file for file in files if file.path not in owners)
    )
    fingerprints = FrozenOrderedDict(
        (
            scope,
            digest((
                "workspace format",
                common,
                fingerprint(
                    FrozenList(
                        file
                        for file in scripts
                        if owners.get(file.path) == scope
                    )
                ),
            )),
        )
        for scope in (PROJECT, *scopes)
        if scope != PROJECT or PROJECT in owners.values()
    )
    return Formatting(fingerprints, owners)


@dataclass(frozen=True, slots=True)
class ProjectFiles:
    all: Sequence[File]
    rust_inputs: Sequence[File]
    shared: Sequence[str]
    paired_unused: bool
    packages: Mapping[str, str]

    def side_for(self, check: str, sides: Sides) -> Side | None:
        return (
            None
            if check == "unused" and self.paired_unused
            else sides.sides.get(check)
        )


def project_files(
    files: Sequence[File],
    metadata: CargoMetadata,
    packages: Sequence[Package],
    loaded: suites.Suites,
    inputs: Inputs,
) -> ProjectFiles:
    entries = exceptions_in(inputs).entries
    shared = FrozenList(entry.path for entry in named(entries))
    paired_unused = mixed_unused(
        entries, FrozenList(file.path for file in files)
    )
    exclusive = rust_suite_files(
        files,
        metadata,
        packages,
        FrozenList(glob for suite in loaded.entries for glob in suite.owns)
        if not loaded.problems
        else FrozenList(),
        shared,
    )
    return ProjectFiles(
        files,
        FrozenList(
            file
            for file in files
            if file.path not in exclusive or owned(file.path, packages)
        ),
        shared,
        paired_unused,
        package_inputs(files, packages, exclusive),
    )


def project_records(
    arguments: Sequence[str],
    context: Context,
    files: ProjectFiles,
    formatting: Mapping[str, str],
) -> FrozenList[UnitRecord]:
    sides = sides_of(arguments)
    paths = paths_of(arguments)
    format_config = option(arguments, "--format-config-key=")
    return FrozenList((
        *(
            (
                "unit",
                check,
                PROJECT,
                key(
                    context,
                    check,
                    PROJECT,
                    digest((format_config, fingerprint(files.all)))
                    if check == "format" and format_config
                    else read_by_globs(files.all, globs)
                    if (globs := paths.get(check)) is not None
                    else project_inputs(
                        files.rust_inputs
                        if context.language == "rust"
                        and check in RUST_SUITE_SCOPED
                        else files.all,
                        files.side_for(check, sides),
                        files.shared,
                    ),
                ),
            )
            for check in checks_of(arguments, "--project=")
            if check != "format" or not formatting
        ),
        *(
            ("unit", "format", scope, key(context, "format", scope, digest))
            for scope, digest in formatting.items()
        ),
    ))


def format_manifests(
    arguments: Sequence[str], inputs: Inputs, listed: str
) -> FrozenList[str]:
    if not format_scoping(arguments):
        return FrozenList()
    files = listing(text(inputs.texts, listed))
    if not any(
        file.path == MANIFEST and file.mode in {"100644", "100755"}
        for file in files
    ):
        return FrozenList()
    return FrozenList((
        MANIFEST,
        *typescript_format.member_manifests(
            files, recorded(inputs, PACKAGE_MANIFEST, MANIFEST)
        ),
    ))


def request(arguments: Sequence[str], inputs: Inputs) -> Request:
    _, _, listed, *_ = operands(arguments)
    manifests = format_manifests(arguments, inputs, listed)
    configs = FrozenList(
        ("tsconfig.json",) * bool(options(arguments, "--source-candidate="))
    )
    return Request(
        FrozenList((
            listed,
            suites.SUITES,
            EXCEPTIONS,
            *options(arguments, "--metadata="),
            *options(arguments, "--pins="),
            *manifests,
            *configs,
        )),
        documents=FrozenList((
            Document(suites.SUITES, suites.SUITE_DOCUMENT),
            EXCEPTIONS_FILE,
            *map(metadata_document, options(arguments, "--metadata=")),
            *map(manifest_document, manifests),
        )),
        wanted=FrozenList(
            sought(inputs, JSONC_TABLE, config) for config in configs
        ),
    )


REDIRECTED_RESOLUTION = FrozenOrderedSet((
    "baseUrl",
    "paths",
    "plugins",
    "rootDirs",
    "typeRoots",
))


def closed_resolution(compiler: JsonValue) -> bool:
    return (
        isinstance(compiler, dict)
        and compiler.get("noResolve") is True
        and compiler.get("types") == []
        and compiler.get("module") == "esnext"
        and compiler.get("libReplacement") is False
        and not any(name in compiler for name in REDIRECTED_RESOLUTION)
    )


def standalone_config(
    config: Mapping[str, JsonValue] | Malformed, files: Sequence[File]
) -> bool:
    if isinstance(config, Malformed):
        return False
    configured = config.get("files")
    listed = FrozenOrderedSet(file.path for file in files)
    return (
        "extends" not in config
        and "references" not in config
        and config.get("include", []) == []
        and isinstance(configured, list)
        and bool(configured)
        and all(isinstance(path, str) and path in listed for path in configured)
        and closed_resolution(config.get("compilerOptions"))
    )


def source_candidates(
    arguments: Sequence[str],
    context: Context,
    files: Sequence[File],
    known: Inputs,
) -> FrozenList[UnitRecord]:
    candidates = checks_of(arguments, "--source-candidate=")
    if (
        not candidates
        or context.language != "typescript"
        or not standalone_config(
            decoded(
                known.records, JSONC_TABLE, text(known.texts, "tsconfig.json")
            ),
            files,
        )
        or not any(file.path == "tsconfig.json" for file in files)
        or any(
            file.mode not in {"100644", "100755"}
            or "node_modules" in file.path.split("/")
            for file in files
        )
    ):
        return FrozenList()
    projects = checks_of(arguments, "--project=")
    inputs = digest((
        option(arguments, "--source-host="),
        source_candidate_inputs(files),
    ))
    return FrozenList(
        (
            "unit",
            check,
            SOURCE_CANDIDATE,
            key(context, check, SOURCE_CANDIDATE, inputs),
        )
        for check in candidates
        if check in projects
    )


def run(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    language, tier, listed = operands(arguments)
    context = Context(
        language,
        option(arguments, "--standards="),
        option(arguments, "--toolchain="),
        FrozenOrderedDict(
            (name, version)
            for name, _, version in (
                tool.partition("=") for tool in options(arguments, "--tool=")
            )
        ),
        option(arguments, "--input-key="),
    )
    files = listing(text(inputs.texts, listed))
    metadata = metadata_at(inputs, option(arguments, "--metadata="))
    packages = workspace(metadata)
    formatting = format_inputs(arguments, files, inputs)
    sides = sides_of(arguments)
    pins = pins_of(text(inputs.texts, option(arguments, "--pins=")))
    loaded = suites.load(
        recorded(inputs, suites.SUITE_DOCUMENT, suites.SUITES),
        language,
        FrozenList(package.name for package in packages),
        FrozenList(pins),
    )
    project = project_files(files, metadata, packages, loaded, inputs)
    chosen = FrozenList(
        (suite, triggers)
        for suite in loaded.entries
        if (triggers := suites.active(suite, tier))
    )
    stray = paths_problems(arguments)
    records: FrozenList[UnitRecord] = FrozenList((
        *project_records(arguments, context, project, formatting.scopes),
        *source_candidates(arguments, context, files, inputs),
        *module_records(arguments, context, files),
        *(
            ("unit", check, name, key(context, check, name, inputs))
            for check in checks_of(arguments, "--package=")
            for name, inputs in project.packages.items()
        ),
        *(
            (
                "unit",
                "suite",
                suite.name,
                key(
                    context,
                    f"suite {suite.command}",
                    suite.name,
                    suite_inputs(
                        triggers,
                        suite.owns,
                        files,
                        project.packages,
                        FrozenList(
                            f"{tool}={required(pins, tool)}"
                            for tool in suite.tools
                        ),
                    ),
                ),
            )
            for suite, triggers in chosen
        ),
        *(("package", package.name) for package in packages),
        *(("package", scope) for scope in formatting.scopes),
        *(
            ("format-file", path, scope)
            for path, scope in formatting.owners.items()
        ),
        *(("suite", suite.name, suite.command) for suite, _ in chosen),
        *(("problem", problem) for problem in loaded.problems),
        *(("problem", problem) for problem in sides.problems),
        *(("problem", problem) for problem in stray),
    ))
    return Outcome(
        FrozenList((json.dumps(records),)),
        1 if loaded.problems or sides.problems or stray else 0,
    )
