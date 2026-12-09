from dataclasses import dataclass, field
from json import dumps
from pathlib import PurePosixPath
from typing import Final, final
lazy from collections.abc import Iterator, Sequence

from checks.base.schema import (
    InvalidInputError,
    JsonValue,
    Malformed,
    Records,
    Schema,
    Wanted,
    accepted,
    decoded,
    valid,
)
from checks.base.values import normalized, reach
from standards_runtime.ordered import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
    OrderedSet,
)

LAYERS: Final = FrozenOrderedSet(("core", "shell"))
LIBRARY_KINDS: Final = FrozenOrderedSet(("lib", "rlib"))


@final
@dataclass(frozen=True, slots=True)
class Package:
    name: str
    path: str
    dependencies: FrozenList[str] = field(default_factory=FrozenList)


@final
@dataclass(frozen=True, slots=True)
class Library:
    name: str
    root: str
    source: str

    def holds(self, file: str) -> bool:
        return file.endswith(".rs") and PurePosixPath(file).is_relative_to(
            folder(self.root)
        )


def relative(path: str, *, root: str) -> str:
    whole, base = PurePosixPath(normalized(path)), normalized(root)
    if not whole.is_relative_to(base):
        return whole.as_posix()
    inner = whole.relative_to(base).as_posix()
    return "" if inner == "." else inner


def folder(path: str) -> str:
    return PurePosixPath(normalized(path)).parent.as_posix()


@final
@dataclass(frozen=True, slots=True)
class TargetPayload:
    name: str | None = None
    src_path: str | None = None
    kind: Sequence[str] = ()


@final
@dataclass(frozen=True, slots=True)
class CargoDependency:
    path: str | None = None


@final
@dataclass(frozen=True, slots=True)
class StandardsMetadata:
    layer: JsonValue = None


@final
@dataclass(frozen=True, slots=True)
class PackageMetadata:
    standards: StandardsMetadata = StandardsMetadata()


@final
@dataclass(frozen=True, slots=True)
class PackagePayload:
    name: str
    manifest_path: str | None = None
    targets: Sequence[TargetPayload] = ()
    dependencies: Sequence[CargoDependency] = ()
    metadata: PackageMetadata | None = None
    publish: Sequence[str] | None = None


@final
@dataclass(frozen=True, slots=True)
class MetadataPayload:
    workspace_root: str = ""
    target_directory: str | None = None
    packages: Sequence[PackagePayload] = ()


@final
@dataclass(frozen=True, slots=True)
class Target:
    name: str | None
    source: str | None
    kinds: FrozenList[str]


@final
@dataclass(frozen=True, slots=True)
class CargoPackage:
    name: str
    manifest: str | None
    targets: FrozenList[Target]
    dependency_paths: FrozenList[str]
    shell: bool
    layer_problem: str | None
    publishable: bool = True


@final
@dataclass(frozen=True, slots=True)
class CargoMetadata:
    root: str
    target_directory: str | None
    packages: FrozenList[CargoPackage]


def package_of(payload: PackagePayload) -> CargoPackage:
    declared = payload.metadata.standards.layer if payload.metadata else None
    return CargoPackage(
        payload.name,
        payload.manifest_path,
        FrozenList(
            Target(target.name, target.src_path, FrozenList(target.kind))
            for target in payload.targets
        ),
        FrozenList(
            dependency.path
            for dependency in payload.dependencies
            if dependency.path is not None
        ),
        declared == "shell",
        None
        if declared is None
        or (isinstance(declared, str) and declared in LAYERS)
        else dumps(declared),
        payload.publish is None or bool(payload.publish),
    )


def metadata_of(document: MetadataPayload | Malformed | None) -> CargoMetadata:
    return metadata_from(
        valid(document) if document is not None else MetadataPayload()
    )


def metadata_from(payload: MetadataPayload) -> CargoMetadata:
    return CargoMetadata(
        payload.workspace_root,
        payload.target_directory,
        FrozenList(map(package_of, payload.packages)),
    )


def is_library(target: Target) -> bool:
    return any(kind in LIBRARY_KINDS for kind in target.kinds)


class IncompleteMetadataError(InvalidInputError):
    def __init__(self, package: str, field: str) -> None:
        super().__init__(f"Cargo metadata for {package} needs {field}")


def source_of(package: CargoPackage, *, target: Target) -> str:
    if target.source is None:
        raise IncompleteMetadataError(package.name, "a target source path")
    return target.source


def library_of(package: CargoPackage, *, root: str) -> Iterator[Library]:
    for target in filter(is_library, package.targets):
        source = source_of(package, target=target)
        yield Library(
            package.name, relative(source, root=root), normalized(source)
        )


def target_kinds(package: CargoPackage) -> FrozenOrderedSet[str]:
    return FrozenOrderedSet(
        kind for target in package.targets for kind in target.kinds
    )


def unpublished_libraries(metadata: CargoMetadata) -> FrozenList[str]:
    return FrozenList(
        package.name
        for package in metadata.packages
        if any(map(is_library, package.targets)) and not package.publishable
    )


def package_roots(metadata: CargoMetadata) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(
        (
            package.name,
            relative(folder(manifest_of(package)), root=metadata.root),
        )
        for package in metadata.packages
    )


def core_packages(packages: Sequence[CargoPackage]) -> FrozenList[CargoPackage]:
    return FrozenList(
        package
        for package in packages
        if any(map(is_library, package.targets)) and not package.shell
    )


def manifest_of(package: CargoPackage) -> str:
    if package.manifest is None:
        raise IncompleteMetadataError(package.name, "a manifest path")
    return package.manifest


def workspace(metadata: CargoMetadata) -> FrozenList[Package]:
    folders = FrozenOrderedDict(
        (folder(manifest_of(member)), member.name)
        for member in metadata.packages
    )
    return FrozenList(
        Package(
            member.name,
            relative(folder(manifest_of(member)), root=metadata.root),
            FrozenList(
                name
                for source in member.dependency_paths
                if (name := folders.get(normalized(source))) is not None
            ),
        )
        for member in metadata.packages
    )


@final
@dataclass(frozen=True, slots=True)
class DiagnosticSpan:
    file_name: str
    is_primary: bool
    line_start: int | None = None


@final
@dataclass(frozen=True, slots=True)
class DiagnosticCode:
    code: str


@final
@dataclass(frozen=True, slots=True)
class Diagnostic:
    message: str
    level: str
    code: DiagnosticCode | None = None
    spans: Sequence[DiagnosticSpan] = ()
    rendered: str | None = None


@final
@dataclass(frozen=True, slots=True)
class DiagnosticTarget:
    src_path: str


@final
@dataclass(frozen=True, slots=True)
class CargoRecord:
    reason: str


@final
@dataclass(frozen=True, slots=True)
class Artifact:
    manifest_path: str


@final
@dataclass(frozen=True, slots=True)
class CompilerMessage:
    target: DiagnosticTarget
    message: Diagnostic


CARGO_RECORD: Final[Schema[CargoRecord]] = Schema("CargoRecord")
ARTIFACT: Final[Schema[Artifact]] = Schema("Artifact")
COMPILER_MESSAGE: Final[Schema[CompilerMessage]] = Schema("CompilerMessage")
DETAILED: Final[FrozenOrderedDict[str, Schema[object]]] = FrozenOrderedDict({
    "compiler-artifact": ARTIFACT,
    "compiler-message": COMPILER_MESSAGE,
})


def cargo_wanted(text: str, *, records: Records) -> FrozenList[Wanted]:
    reasons = FrozenList(
        Wanted(CARGO_RECORD, line)
        for line in text.splitlines()
        if line.lstrip().startswith("{")
    )
    return reasons + FrozenList(
        Wanted(schema, wanted.text)
        for wanted in reasons
        if isinstance(record := records.get(wanted), CargoRecord)
        and (schema := DETAILED.get(record.reason)) is not None
    )


def cargo_records(
    text: str, *, records: Records
) -> Iterator[Artifact | CompilerMessage]:
    for line in text.splitlines():
        if line.lstrip().startswith("{"):
            yield from detailed(line, records=records)


def detailed(
    line: str, *, records: Records
) -> Iterator[Artifact | CompilerMessage]:
    record = decoded(records, schema=CARGO_RECORD, source=line)
    if isinstance(record, Malformed):
        return
    if record.reason == "compiler-artifact":
        yield accepted(records, schema=ARTIFACT, source=line)
    elif record.reason == "compiler-message":
        yield accepted(records, schema=COMPILER_MESSAGE, source=line)


def owner(file: str, *, packages: Sequence[Package]) -> Package | None:
    owners = FrozenList(
        package
        for package in packages
        if not package.path or file.startswith(f"{package.path}/")
    )
    return max(owners, key=lambda package: len(package.path), default=None)


def owned(file: str, *, packages: Sequence[Package]) -> str:
    package = owner(file, packages=packages)
    return package.name if package else ""


def dependencies(
    names: OrderedSet[str], *, packages: Sequence[Package]
) -> FrozenOrderedSet[str]:
    return reach(
        names,
        edges=FrozenOrderedDict(
            (package.name, package.dependencies) for package in packages
        ),
    )


def dependents(
    names: OrderedSet[str], *, packages: Sequence[Package]
) -> FrozenOrderedSet[str]:
    return reach(
        names,
        edges=FrozenOrderedDict(
            (
                package.name,
                FrozenList(
                    other.name
                    for other in packages
                    if package.name in other.dependencies
                ),
            )
            for package in packages
        ),
    )
