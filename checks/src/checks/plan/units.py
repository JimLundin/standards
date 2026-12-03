import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Literal
lazy from collections.abc import Container, Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.base.exceptions import EXCEPTIONS, Exceptions, mixed_unused, named
from checks.base.schema import JsonValue, Malformed
from checks.base.sides import OTHER, Side, language_of, side_of
from checks.base.values import matches, required
from checks.plan import suites
from checks.rules.rust.cargo import (
    CargoMetadata,
    Package,
    dependencies,
    owned,
    relative,
)
from checks.rules.typescript import typescript_format
lazy from checks.base.git_index import File
lazy from checks.base.package_json import Manifests

type UnitRecord = tuple[Literal["unit"], str, str, str]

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


def module_inputs(
    files: Sequence[File], language: str
) -> FrozenOrderedDict[str, str]:
    modules = FrozenOrderedDict(
        (file.path, file.blob)
        for file in files
        if language_of(file.path) == language
        and side_of(file.path) == "sources"
    )
    shared = fingerprint(
        FrozenList(
            file
            for file in files
            if file.path not in modules
            and not any_match(file.path, READ_BY_NO_CHECK)
        )
    )
    return FrozenOrderedDict(
        (path, digest((shared, blob))) for path, blob in modules.items()
    )


@dataclass(frozen=True, slots=True)
class Formatting:
    scopes: FrozenOrderedDict[str, str] = field(
        default_factory=FrozenOrderedDict
    )
    owners: FrozenOrderedDict[str, str] = field(
        default_factory=FrozenOrderedDict
    )


def format_inputs(files: Sequence[File], manifests: Manifests) -> Formatting:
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


def project_files(
    files: Sequence[File],
    metadata: CargoMetadata,
    packages: Sequence[Package],
    loaded: suites.Suites,
    exceptions: Exceptions,
) -> ProjectFiles:
    entries = exceptions.entries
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
    config: Mapping[str, JsonValue] | Malformed | None, files: Sequence[File]
) -> bool:
    if config is None or isinstance(config, Malformed):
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


@dataclass(frozen=True, slots=True)
class SourceCandidate:
    check: str
    host: str


def source_candidates(
    candidate: SourceCandidate,
    context: Context,
    files: Sequence[File],
    config: Mapping[str, JsonValue] | Malformed | None,
) -> FrozenList[UnitRecord]:
    if (
        context.language != "typescript"
        or not standalone_config(config, files)
        or not any(file.path == "tsconfig.json" for file in files)
        or any(
            file.mode not in {"100644", "100755"}
            or "node_modules" in file.path.split("/")
            for file in files
        )
    ):
        return FrozenList()
    inputs = digest((candidate.host, source_candidate_inputs(files)))
    check = candidate.check
    return FrozenList((
        (
            "unit",
            check,
            SOURCE_CANDIDATE,
            key(context, check, SOURCE_CANDIDATE, inputs),
        ),
    ))
