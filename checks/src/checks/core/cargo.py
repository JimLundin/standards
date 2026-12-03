import json
from dataclasses import dataclass, field
from pathlib import PurePosixPath
lazy from collections.abc import Iterator, Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.core.values import (
    Document,
    Inputs,
    InvalidInputError,
    Malformed,
    Records,
    Schema,
    Wanted,
    accepted,
    decoded,
    normalized,
    required,
)
lazy from checks.core.schema import JsonValue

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
    id: str | None = None
    version: str | None = None
    source: str | None = None
    manifest_path: str | None = None
    targets: Sequence[TargetPayload] = ()
    dependencies: Sequence[CargoDependency] = ()
    metadata: PackageMetadata | None = None


@dataclass(frozen=True, slots=True)
class EdgeKindPayload:
    kind: str | None = None


@dataclass(frozen=True, slots=True)
class EdgePayload:
    pkg: str
    dep_kinds: Sequence[EdgeKindPayload] = ()


@dataclass(frozen=True, slots=True)
class NodePayload:
    id: str
    deps: Sequence[EdgePayload] = ()
    features: Sequence[str] = ()


@dataclass(frozen=True, slots=True)
class ResolvePayload:
    nodes: Sequence[NodePayload] = ()


@dataclass(frozen=True, slots=True)
class MetadataPayload:
    workspace_root: str = ""
    target_directory: str | None = None
    packages: Sequence[PackagePayload] = ()
    workspace_members: Sequence[str] = ()
    resolve: ResolvePayload | None = None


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
class Resolved:
    id: str
    name: str
    version: str
    source: str | None
    path: str | None
    features: FrozenList[str]
    edges: FrozenOrderedDict[str, FrozenOrderedSet[str]]


@dataclass(frozen=True, slots=True)
class CargoMetadata:
    root: str
    target_directory: str | None
    packages: FrozenList[CargoPackage]
    graph: FrozenOrderedDict[str, Resolved] = field(
        default_factory=FrozenOrderedDict
    )
    members: FrozenOrderedSet[str] = field(default_factory=FrozenOrderedSet)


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


def edge_kinds(edge: EdgePayload) -> FrozenOrderedSet[str]:
    return FrozenOrderedSet(kind.kind or "normal" for kind in edge.dep_kinds)


def resolved_of(
    node: NodePayload, package: PackagePayload, root: str
) -> Resolved:
    return Resolved(
        node.id,
        package.name,
        package.version or "",
        package.source,
        relative(folder(package.manifest_path), root)
        if package.source is None and package.manifest_path is not None
        else None,
        FrozenList(node.features),
        FrozenOrderedDict((edge.pkg, edge_kinds(edge)) for edge in node.deps),
    )


def graph_of(payload: MetadataPayload) -> FrozenOrderedDict[str, Resolved]:
    if payload.resolve is None:
        return FrozenOrderedDict()
    packages = FrozenOrderedDict(
        (package.id, package)
        for package in payload.packages
        if package.id is not None
    )
    return FrozenOrderedDict(
        (
            node.id,
            resolved_of(
                node, package_for(packages, node), payload.workspace_root
            ),
        )
        for node in payload.resolve.nodes
    )


def package_for(
    packages: Mapping[str, PackagePayload], node: NodePayload
) -> PackagePayload:
    match packages.get(node.id):
        case None:
            raise IncompleteMetadataError(node.id, "its package entry")
        case package:
            return package


METADATA: Schema[MetadataPayload] = Schema("MetadataPayload")


def metadata_document(path: str) -> Document:
    return Document(path, METADATA)


def metadata_at(inputs: Inputs, path: str) -> CargoMetadata:
    if path not in inputs.texts:
        return metadata_from(MetadataPayload())
    source = required(inputs.texts, path)
    return metadata_from(accepted(inputs.records, METADATA, source))


def metadata_from(payload: MetadataPayload) -> CargoMetadata:
    return CargoMetadata(
        payload.workspace_root,
        payload.target_directory,
        FrozenList(map(package_of, payload.packages)),
        graph_of(payload),
        FrozenOrderedSet(payload.workspace_members),
    )


def closure(
    metadata: CargoMetadata,
    names: FrozenOrderedSet[str],
    kinds: FrozenOrderedSet[str],
) -> FrozenList[Resolved]:
    graph = metadata.graph
    roots = FrozenOrderedSet(
        node.id
        for node in graph.values()
        if node.id in metadata.members and node.name in names
    )
    reached = reach(
        roots,
        FrozenOrderedDict(
            (
                node.id,
                FrozenList(
                    target
                    for target, used in node.edges.items()
                    if used & kinds
                ),
            )
            for node in graph.values()
        ),
    )
    return FrozenList(
        node
        for identity in reached
        if (node := graph.get(identity)) is not None
    )


def is_library(target: Target) -> bool:
    return any(kind in LIBRARY_KINDS for kind in target.kinds)


class IncompleteMetadataError(InvalidInputError):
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


CARGO_RECORD: Schema[CargoRecord] = Schema("CargoRecord")
ARTIFACT: Schema[Artifact] = Schema("Artifact")
COMPILER_MESSAGE: Schema[CompilerMessage] = Schema("CompilerMessage")
DETAILED: FrozenOrderedDict[str, Schema[object]] = FrozenOrderedDict({
    "compiler-artifact": ARTIFACT,
    "compiler-message": COMPILER_MESSAGE,
})


def cargo_wanted(lines: Sequence[str], records: Records) -> FrozenList[Wanted]:
    reasons = FrozenList(
        Wanted(CARGO_RECORD, line)
        for line in lines
        if line.lstrip().startswith("{")
    )
    return reasons + FrozenList(
        Wanted(schema, wanted.text)
        for wanted in reasons
        if isinstance(record := records.get(wanted), CargoRecord)
        and (schema := DETAILED.get(record.reason)) is not None
    )


def cargo_records(
    lines: Sequence[str], records: Records
) -> Iterator[Artifact | CompilerMessage]:
    for line in lines:
        if not line.lstrip().startswith("{"):
            continue
        record = decoded(records, CARGO_RECORD, line)
        if isinstance(record, Malformed):
            continue
        match record.reason:
            case "compiler-artifact":
                yield accepted(records, ARTIFACT, line)
            case "compiler-message":
                yield accepted(records, COMPILER_MESSAGE, line)
            case _:
                pass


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
