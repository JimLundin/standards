from dataclasses import field
from typing import Final, final
lazy from collections.abc import Sequence

from checks.base.schema import Malformed
from checks.base.values import Outcome, listing
from standards_runtime.collections import FrozenList
from standards_runtime.records import record
from standards_runtime.results import Err, Ok, Result

from standards_rust.rules.cargo import (
    CargoPackage,
    IncompleteMetadataError,
    MetadataPayload,
    core_packages,
    manifest_of,
    metadata_of,
    relative,
    target_kinds,
)

UNLISTED: Final = "the project has no Cargo.toml"
LAYER: Final = "package.metadata.standards.layer"
USE: Final = f'fix: set {LAYER} to "core" or "shell"'
CORELESS: Final = (
    "has binaries but no no_std library to hold the pure core; fix: add a"
    " `#![no_std]` library package for the core, or set"
    f' {LAYER} = "shell" on this package'
)


def manifest(root: str, *, package: CargoPackage) -> str:
    return relative(manifest_of(package), root=root)


def layer_issues(
    root: str, *, packages: Sequence[CargoPackage]
) -> FrozenList[str]:
    return FrozenList(
        f"{manifest(root, package=package)}: {LAYER} is {problem}; {USE}"
        for package in packages
        if (problem := package.layer_problem) is not None
    )


def run(
    document: MetadataPayload | Malformed | None,
) -> Result[Outcome, Malformed]:
    metadata = metadata_of(document)
    if isinstance(metadata, Malformed):
        return Err(error=metadata)
    root = metadata.root
    packages = metadata.packages
    libraries = FrozenList(package.name for package in core_packages(packages))
    coreless = (
        ()
        if libraries
        else FrozenList(
            f"{manifest(root, package=package)}: {CORELESS}"
            for package in packages
            if "bin" in target_kinds(package) and not package.shell
        )
    )
    if issues := (*layer_issues(root, packages=packages), *coreless):
        return Ok(value=Outcome(lines=FrozenList(issues), status=1))
    return Ok(value=listing(libraries))


@final
@record
class Layers:
    libraries: FrozenList[str] = field(default_factory=FrozenList)
    problem: str | None = None


def layered(document: MetadataPayload | Malformed | None) -> Layers:
    if document is None:
        return Layers(problem=UNLISTED)
    try:
        found = run(document)
    except IncompleteMetadataError as error:
        return Layers(problem=f"core-libraries: {error}")
    if isinstance(found, Err):
        return Layers(problem=f"core-libraries: {found.error.message}")
    outcome = found.value
    if outcome.status:
        return Layers(problem="\n".join(outcome.lines) or UNLISTED)
    return Layers(libraries=FrozenList(outcome.lines))
