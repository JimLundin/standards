from pathlib import PurePosixPath
from typing import Final, final
lazy from collections.abc import Iterator, Mapping, Sequence

from checks.base.schema import EMPTY_MAPPING
from checks.base.values import absolute, normalized
from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
    OrderedSet,
)
from standards_runtime.records import record
from standards_runtime.results import Err, Ok, Result, collected

from standards_rust.rules.cargo import (
    CargoDependency,
    MetadataPayload,
    PackageMetadata,
    PackagePayload,
    StandardsMetadata,
    TargetPayload,
)
from standards_rust.rules.rust_config import (
    CargoDependencies,
    CargoManifest,
    CargoMetadataTable,
    CargoPackageTable,
    CargoSharedPackage,
    CargoStandards,
    CargoTarget,
    CargoWorkspace,
    DependencySpec,
)

MANIFEST: Final = "Cargo.toml"
LIBRARY: Final = "src/lib.rs"
MAIN: Final = "src/main.rs"
BUILD: Final = "build.rs"


@final
@record
class Section:
    kind: str
    folder: str
    auto: str


SECTIONS: Final = FrozenList((
    Section(kind="bin", folder="src/bin", auto="autobins"),
    Section(kind="example", folder="examples", auto="autoexamples"),
    Section(kind="test", folder="tests", auto="autotests"),
    Section(kind="bench", folder="benches", auto="autobenches"),
))
LAYOUT: Final = FrozenList((
    LIBRARY,
    MAIN,
    BUILD,
    *(
        f"{section.folder}/{glob}"
        for section in SECTIONS
        for glob in ("*.rs", "*/main.rs")
    ),
))


@final
@record
class Member:
    folder: str
    manifest: CargoManifest
    files: FrozenOrderedSet[str]


def workspace_of(manifest: CargoManifest) -> CargoWorkspace:
    return manifest.get("workspace", CargoWorkspace())


def package_of(manifest: CargoManifest) -> CargoPackageTable:
    return manifest.get("package", CargoPackageTable())


def member_patterns(manifest: CargoManifest) -> FrozenList[str]:
    own = (".",) if "package" in manifest else ()
    return FrozenList((*own, *workspace_of(manifest).get("members", ())))


def discovered(
    files: OrderedSet[str], *, base: str
) -> Iterator[tuple[str, str]]:
    for path in sorted(files):
        inner = path.removeprefix(f"{base}/")
        name, _, rest = inner.partition("/")
        if inner != path:
            yield (name if rest else name.removesuffix(".rs")), path


def kinds(target: CargoTarget, *, default: str) -> FrozenList[str]:
    if target.get("proc-macro"):
        return FrozenList(("proc-macro",))
    return FrozenList(target.get("crate-type") or (default,))


@final
@record
class Target:
    name: str
    path: str
    kinds: FrozenList[str]


def library(name: str, *, member: Member) -> Iterator[Target]:
    automatic = package_of(member.manifest).get("autolib", True)
    found = automatic and LIBRARY in member.files
    table = member.manifest.get("lib", CargoTarget() if found else None)
    if table is not None:
        yield Target(
            name=table.get("name", name.replace("-", "_")),
            path=table.get("path", LIBRARY),
            kinds=kinds(table, default="lib"),
        )


def automatic(
    name: str, *, member: Member, section: Section
) -> FrozenOrderedDict[str, str]:
    package = package_of(member.manifest)
    binary = section.kind == "bin" and MAIN in member.files
    main = ((name, MAIN),) if binary else ()
    found = FrozenOrderedDict((
        *main,
        *discovered(member.files, base=section.folder),
    ))
    return found if package.get(section.auto, True) else FrozenOrderedDict()


def explicit(member: Member, *, kind: str) -> Sequence[CargoTarget]:
    match kind:
        case "bin":
            return member.manifest.get("bin", ())
        case "example":
            return member.manifest.get("example", ())
        case "test":
            return member.manifest.get("test", ())
        case _:
            return member.manifest.get("bench", ())


def declared(
    name: str, *, member: Member, section: Section
) -> Iterator[Target]:
    found = automatic(name, member=member, section=section)
    named = FrozenOrderedDict(
        (
            target.get("name") or PurePosixPath(target.get("path", "")).stem,
            target,
        )
        for target in explicit(member, kind=section.kind)
    )
    placed = FrozenList(
        (
            key,
            target,
            target.get("path")
            or found.get(key)
            or f"{section.folder}/{key}.rs",
        )
        for key, target in named.items()
    )
    taken = FrozenOrderedSet(path for _, _, path in placed)
    yield from (
        Target(name=key, path=path, kinds=FrozenList((section.kind,)))
        for key, path in found.items()
        if key not in named and path not in taken
    )
    yield from (
        Target(name=key, path=path, kinds=kinds(target, default=section.kind))
        for key, target, path in placed
    )


def build_script(member: Member) -> Iterator[Target]:
    build = package_of(member.manifest).get("build", BUILD in member.files)
    if script := BUILD if build is True else build:
        yield Target(
            name="build-script-build",
            path=script,
            kinds=FrozenList(("custom-build",)),
        )


def targets(name: str, *, member: Member) -> Iterator[TargetPayload]:
    found = (
        *library(name, member=member),
        *(
            target
            for section in SECTIONS
            for target in declared(name, member=member, section=section)
        ),
        *build_script(member),
    )
    for target in found:
        yield TargetPayload(
            name=target.name,
            src_path=f"{member.folder}/{target.path}",
            kind=target.kinds,
        )


def tables(manifest: CargoManifest) -> Iterator[CargoDependencies]:
    platforms = manifest.get("target", EMPTY_MAPPING).values()
    for table in (manifest, *platforms):
        yield table.get("dependencies", EMPTY_MAPPING)
        yield table.get("dev-dependencies", EMPTY_MAPPING)
        yield table.get("build-dependencies", EMPTY_MAPPING)


def path_of(spec: str | DependencySpec) -> str:
    return "" if isinstance(spec, str) else spec.get("path", "")


def located(base: str, *, spec: str | DependencySpec) -> Iterator[str]:
    if path := path_of(spec):
        yield normalized(f"{base}/{path}")


def dependency_paths(
    root: str,
    *,
    folder: str,
    name: str,
    spec: str | DependencySpec,
    shared: CargoDependencies,
) -> Iterator[str]:
    inherited = not isinstance(spec, str) and spec.get("workspace", False)
    if not inherited:
        yield from located(folder, spec=spec)
    elif (workspace_spec := shared.get(name)) is not None:
        yield from located(root, spec=workspace_spec)


def dependencies(
    root: str, *, member: Member, shared: CargoDependencies
) -> Iterator[CargoDependency]:
    for table in tables(member.manifest):
        yield from (
            CargoDependency(path=path)
            for name, spec in table.items()
            for path in dependency_paths(
                root, folder=member.folder, name=name, spec=spec, shared=shared
            )
        )


def shared_package(workspace: CargoWorkspace) -> CargoSharedPackage:
    return workspace.get("package", CargoSharedPackage())


def published(
    package: CargoPackageTable, *, workspace: CargoWorkspace
) -> Sequence[str] | None:
    value = package.get("publish", True)
    chosen = (
        shared_package(workspace).get("publish", True)
        if isinstance(value, Mapping)
        else value
    )
    if chosen is True:
        return None
    return () if chosen is False else chosen


def standards_of(package: CargoPackageTable) -> PackageMetadata | None:
    metadata = package.get("metadata", CargoMetadataTable())
    if "standards" not in metadata:
        return None
    standards = metadata.get("standards", CargoStandards())
    return PackageMetadata(
        standards=StandardsMetadata(layer=standards.get("layer"))
    )


@final
@record
class NamelessPackage:
    folder: str

    @property
    def message(self) -> str:
        return (
            f"{self.folder}/{MANIFEST} names no package; fix: set package.name"
        )


def package_payload(
    root: str, *, member: Member, workspace: CargoWorkspace
) -> Result[PackagePayload, NamelessPackage]:
    package = package_of(member.manifest)
    if "name" not in package:
        return Err(error=NamelessPackage(folder=member.folder))
    name = package.get("name", "")
    return Ok(
        value=PackagePayload(
            name=name,
            manifest_path=f"{member.folder}/{MANIFEST}",
            targets=FrozenList(targets(name, member=member)),
            dependencies=FrozenList(
                dependencies(
                    root,
                    member=member,
                    shared=workspace.get("dependencies", EMPTY_MAPPING),
                )
            ),
            metadata=standards_of(package),
            publish=published(package, workspace=workspace),
        )
    )


def metadata(
    root: str,
    *,
    manifest: CargoManifest,
    members: Sequence[Member],
    target: str | None,
) -> Result[MetadataPayload, NamelessPackage]:
    workspace = workspace_of(manifest)
    unique = FrozenOrderedDict((member.folder, member) for member in members)
    packages = collected(
        package_payload(root, member=member, workspace=workspace)
        for member in unique.values()
    )
    if isinstance(packages, Err):
        return packages
    return Ok(
        value=MetadataPayload(
            workspace_root=root,
            target_directory=normalized(absolute(target or "target", cwd=root)),
            packages=packages.value,
        )
    )
