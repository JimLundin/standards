import json
from dataclasses import dataclass, field
from pathlib import PurePosixPath
lazy from collections.abc import Iterator, Mapping, Sequence

from ordered import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.core.decoding import DecodeError, JsonValue, decode_json
from checks.core.values import normalized

LAYERS = FrozenOrderedSet(("core", "shell"))
LIBRARY_KINDS = FrozenOrderedSet(("lib", "rlib"))


@dataclass(frozen=True, slots=True)
class Package:
    name: str
    path: str
    dependencies: FrozenList[str] = field(default_factory=FrozenList)


@dataclass(frozen=True, slots=True)
class Library:
    name: str
    root: str
    source: str

    def holds(self, file: str) -> bool:
        return file.endswith(".rs") and PurePosixPath(file).is_relative_to(
            folder(self.root)
        )


def relative(path: str, root: str) -> str:
    whole, base = PurePosixPath(normalized(path)), normalized(root)
    if not whole.is_relative_to(base):
        return whole.as_posix()
    inner = whole.relative_to(base).as_posix()
    return "" if inner == "." else inner


def folder(path: str) -> str:
    return PurePosixPath(normalized(path)).parent.as_posix()


@dataclass(frozen=True, slots=True)
class TargetPayload:
    name: str | None = None
    src_path: str | None = None
    kind: Sequence[str] = ()


@dataclass(frozen=True, slots=True)
class CargoDependency:
    path: str | None = None


@dataclass(frozen=True, slots=True)
class StandardsMetadata:
    layer: JsonValue = None


@dataclass(frozen=True, slots=True)
class PackageMetadata:
    standards: StandardsMetadata = StandardsMetadata()


@dataclass(frozen=True, slots=True)
class PackagePayload:
    name: str
    manifest_path: str | None = None
    targets: Sequence[TargetPayload] = ()
    dependencies: Sequence[CargoDependency] = ()
    metadata: PackageMetadata | None = None


@dataclass(frozen=True, slots=True)
class MetadataPayload:
    workspace_root: str = ""
    target_directory: str | None = None
    packages: Sequence[PackagePayload] = ()


@dataclass(frozen=True, slots=True)
class Target:
    name: str | None
    source: str | None
    kinds: FrozenList[str]


@dataclass(frozen=True, slots=True)
class CargoPackage:
    name: str
    manifest: str | None
    targets: FrozenList[Target]
    dependency_paths: FrozenList[str]
    shell: bool
    layer_problem: str | None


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
        else json.dumps(declared),
    )


def read_metadata(source: str | None) -> CargoMetadata:
    payload = (
        decode_json(source, MetadataPayload)
        if source is not None
        else MetadataPayload()
    )
    return CargoMetadata(
        payload.workspace_root,
        payload.target_directory,
        FrozenList(map(package_of, payload.packages)),
    )


def is_library(target: Target) -> bool:
    return any(kind in LIBRARY_KINDS for kind in target.kinds)


class IncompleteMetadataError(DecodeError):
    def __init__(self, package: str, field: str) -> None:
        super().__init__(f"Cargo metadata for {package} needs {field}")


def source_of(package: CargoPackage, target: Target) -> str:
    if target.source is None:
        raise IncompleteMetadataError(package.name, "a target source path")
    return target.source


def library_of(package: CargoPackage, root: str) -> Iterator[Library]:
    for target in filter(is_library, package.targets):
        source = source_of(package, target)
        yield Library(package.name, relative(source, root), normalized(source))


def target_kinds(package: CargoPackage) -> FrozenOrderedSet[str]:
    return FrozenOrderedSet(
        kind for target in package.targets for kind in target.kinds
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
            relative(folder(manifest_of(member)), metadata.root),
            FrozenList(
                name
                for source in member.dependency_paths
                if (name := folders.get(normalized(source))) is not None
            ),
        )
        for member in metadata.packages
    )


@dataclass(frozen=True, slots=True)
class DiagnosticSpan:
    file_name: str
    is_primary: bool
    line_start: int | None = None


@dataclass(frozen=True, slots=True)
class DiagnosticCode:
    code: str


@dataclass(frozen=True, slots=True)
class Diagnostic:
    message: str
    level: str
    code: DiagnosticCode | None = None
    spans: Sequence[DiagnosticSpan] = ()


@dataclass(frozen=True, slots=True)
class DiagnosticTarget:
    src_path: str


@dataclass(frozen=True, slots=True)
class CargoRecord:
    reason: str


@dataclass(frozen=True, slots=True)
class Artifact:
    manifest_path: str


@dataclass(frozen=True, slots=True)
class CompilerMessage:
    target: DiagnosticTarget
    message: Diagnostic


def cargo_records(lines: Sequence[str]) -> Iterator[Artifact | CompilerMessage]:
    for line in lines:
        if not line.lstrip().startswith("{"):
            continue
        try:
            reason = decode_json(line, CargoRecord).reason
        except DecodeError:
            continue
        match reason:
            case "compiler-artifact":
                yield decode_json(line, Artifact)
            case "compiler-message":
                yield decode_json(line, CompilerMessage)
            case _:
                continue


def owner(file: str, packages: Sequence[Package]) -> Package | None:
    owners = FrozenList(
        package
        for package in packages
        if not package.path or file.startswith(f"{package.path}/")
    )
    return max(owners, key=lambda package: len(package.path), default=None)


def owned(file: str, packages: Sequence[Package]) -> str:
    package = owner(file, packages)
    return package.name if package else ""


def reach(
    names: FrozenOrderedSet[str], edges: Mapping[str, Sequence[str]]
) -> FrozenOrderedSet[str]:
    more = FrozenOrderedSet(
        other
        for name in names
        for other in edges.get(name, ())
        if other not in names
    )
    return reach(names | more, edges) if more else names


def dependencies(
    names: FrozenOrderedSet[str], packages: Sequence[Package]
) -> FrozenOrderedSet[str]:
    return reach(
        names,
        FrozenOrderedDict(
            (package.name, package.dependencies) for package in packages
        ),
    )


def dependents(
    names: FrozenOrderedSet[str], packages: Sequence[Package]
) -> FrozenOrderedSet[str]:
    return reach(
        names,
        FrozenOrderedDict(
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
