from dataclasses import field
from json import dumps
from pathlib import PurePosixPath
from typing import Final, final
lazy from collections.abc import Iterator, Sequence

from checks.base.schema import (
    JsonValue,
    Malformed,
    Records,
    Schema,
    Wanted,
    decoded,
)
from checks.base.values import normalized, reach
from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
    OrderedSet,
)
from standards_runtime.records import record
from standards_runtime.results import Err, Ok, Result, collected

LAYERS: Final = FrozenOrderedSet(("core", "shell"))
LIBRARY_KINDS: Final = FrozenOrderedSet(("lib", "rlib"))


@final
@record
class Package:
    name: str
    path: str
    dependencies: FrozenList[str] = field(default_factory=FrozenList)


@final
@record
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
@record
class TargetPayload:
    name: str | None = None
    src_path: str | None = None
    kind: Sequence[str] = ()


@final
@record
class CargoDependency:
    path: str | None = None


@final
@record
class StandardsMetadata:
    layer: JsonValue = None


@final
@record
class PackageMetadata:
    standards: StandardsMetadata = StandardsMetadata()


@final
@record
class PackagePayload:
    name: str
    manifest_path: str | None = None
    targets: Sequence[TargetPayload] = ()
    dependencies: Sequence[CargoDependency] = ()
    metadata: PackageMetadata | None = None
    publish: Sequence[str] | None = None


@final
@record
class MetadataPayload:
    workspace_root: str = ""
    target_directory: str | None = None
    packages: Sequence[PackagePayload] = ()


@final
@record
class Target:
    name: str | None
    source: str | None
    kinds: FrozenList[str]


@final
@record
class CargoPackage:
    name: str
    manifest: str | None
    targets: FrozenList[Target]
    dependency_paths: FrozenList[str]
    shell: bool
    layer_problem: str | None
    publishable: bool = True


@final
@record
class CargoMetadata:
    root: str
    target_directory: str | None
    packages: FrozenList[CargoPackage]


def package_of(payload: PackagePayload) -> CargoPackage:
    declared = payload.metadata.standards.layer if payload.metadata else None
    return CargoPackage(
        name=payload.name,
        manifest=payload.manifest_path,
        targets=FrozenList(
            Target(
                name=target.name,
                source=target.src_path,
                kinds=FrozenList(target.kind),
            )
            for target in payload.targets
        ),
        dependency_paths=FrozenList(
            dependency.path
            for dependency in payload.dependencies
            if dependency.path is not None
        ),
        shell=declared == "shell",
        layer_problem=None
        if declared is None
        or (isinstance(declared, str) and declared in LAYERS)
        else dumps(declared),
        publishable=payload.publish is None or bool(payload.publish),
    )


def metadata_of(
    document: Result[MetadataPayload, Malformed] | None,
) -> Result[CargoMetadata, Malformed]:
    match document:
        case Err():
            return document
        case None:
            return Ok(value=metadata_from(MetadataPayload()))
        case _:
            return Ok(value=metadata_from(document.value))


def metadata_from(payload: MetadataPayload) -> CargoMetadata:
    return CargoMetadata(
        root=payload.workspace_root,
        target_directory=payload.target_directory,
        packages=FrozenList(map(package_of, payload.packages)),
    )


def is_library(target: Target) -> bool:
    return any(kind in LIBRARY_KINDS for kind in target.kinds)


@final
@record
class IncompleteMetadata:
    package: str
    needs: str

    @property
    def message(self) -> str:
        return f"Cargo metadata for {self.package} needs {self.needs}"


type Complete[T] = Result[T, IncompleteMetadata]


def source_of(package: CargoPackage, *, target: Target) -> Complete[str]:
    if target.source is None:
        return Err(
            error=IncompleteMetadata(
                package=package.name, needs="a target source path"
            )
        )
    return Ok(value=target.source)


def library_at(package: CargoPackage, *, root: str, source: str) -> Library:
    return Library(
        name=package.name,
        root=relative(source, root=root),
        source=normalized(source),
    )


def library_of(
    package: CargoPackage, *, root: str
) -> Complete[FrozenList[Library]]:
    sources = collected(
        source_of(package, target=target)
        for target in filter(is_library, package.targets)
    )
    if isinstance(sources, Err):
        return sources
    return Ok(
        value=FrozenList(
            library_at(package, root=root, source=source)
            for source in sources.value
        )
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


def package_roots(
    metadata: CargoMetadata,
) -> Complete[FrozenOrderedDict[str, str]]:
    folders = folders_of(metadata.packages)
    if isinstance(folders, Err):
        return folders
    return Ok(
        value=FrozenOrderedDict(
            (package.name, relative(found, root=metadata.root))
            for package, found in folders.value
        )
    )


def core_packages(packages: Sequence[CargoPackage]) -> FrozenList[CargoPackage]:
    return FrozenList(
        package
        for package in packages
        if any(map(is_library, package.targets)) and not package.shell
    )


def manifest_of(package: CargoPackage) -> Complete[str]:
    if package.manifest is None:
        return Err(
            error=IncompleteMetadata(
                package=package.name, needs="a manifest path"
            )
        )
    return Ok(value=package.manifest)


def folders_of(
    packages: Sequence[CargoPackage],
) -> Complete[FrozenList[tuple[CargoPackage, str]]]:
    return collected(map(folder_of, packages))


def folder_of(package: CargoPackage) -> Complete[tuple[CargoPackage, str]]:
    path = manifest_of(package)
    if isinstance(path, Err):
        return path
    return Ok(value=(package, folder(path.value)))


def members_of(
    folders: Sequence[tuple[CargoPackage, str]], *, root: str
) -> FrozenList[Package]:
    names = FrozenOrderedDict((found, member.name) for member, found in folders)
    return FrozenList(
        Package(
            name=member.name,
            path=relative(found, root=root),
            dependencies=FrozenList(
                name
                for source in member.dependency_paths
                if (name := names.get(normalized(source))) is not None
            ),
        )
        for member, found in folders
    )


def workspace(metadata: CargoMetadata) -> Complete[FrozenList[Package]]:
    folders = folders_of(metadata.packages)
    if isinstance(folders, Err):
        return folders
    return Ok(value=members_of(folders.value, root=metadata.root))


@final
@record
class DiagnosticSpan:
    file_name: str
    is_primary: bool
    line_start: int | None = None


@final
@record
class DiagnosticCode:
    code: str


@final
@record
class Diagnostic:
    message: str
    level: str
    code: DiagnosticCode | None = None
    spans: Sequence[DiagnosticSpan] = ()
    rendered: str | None = None


@final
@record
class DiagnosticTarget:
    src_path: str


@final
@record
class CargoRecord:
    reason: str


@final
@record
class Artifact:
    manifest_path: str


@final
@record
class CompilerMessage:
    target: DiagnosticTarget
    message: Diagnostic


CARGO_RECORD: Final[Schema[CargoRecord]] = Schema(name="CargoRecord")
ARTIFACT: Final[Schema[Artifact]] = Schema(name="Artifact")
COMPILER_MESSAGE: Final[Schema[CompilerMessage]] = Schema(
    name="CompilerMessage"
)
DETAILED: Final[FrozenOrderedDict[str, Schema[object]]] = FrozenOrderedDict({
    "compiler-artifact": ARTIFACT,
    "compiler-message": COMPILER_MESSAGE,
})


def cargo_wanted(text: str, *, records: Records) -> FrozenList[Wanted]:
    reasons = FrozenList(
        Wanted(schema=CARGO_RECORD, text=line)
        for line in text.splitlines()
        if line.lstrip().startswith("{")
    )
    return reasons + FrozenList(
        Wanted(schema=schema, text=wanted.text)
        for wanted in reasons
        if isinstance(
            record := decoded(records, schema=CARGO_RECORD, source=wanted.text),
            Ok,
        )
        and (schema := DETAILED.get(record.value.reason)) is not None
    )


def cargo_records(
    text: str, *, records: Records
) -> Result[FrozenList[Artifact | CompilerMessage], Malformed]:
    return collected(
        found
        for line in text.splitlines()
        if line.lstrip().startswith("{")
        for found in detailed(line, records=records)
    )


def detailed(
    line: str, *, records: Records
) -> Iterator[Result[Artifact | CompilerMessage, Malformed]]:
    record = decoded(records, schema=CARGO_RECORD, source=line)
    if isinstance(record, Err):
        return
    if record.value.reason == "compiler-artifact":
        yield decoded(records, schema=ARTIFACT, source=line)
    elif record.value.reason == "compiler-message":
        yield decoded(records, schema=COMPILER_MESSAGE, source=line)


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
