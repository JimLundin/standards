from typing import TYPE_CHECKING

from ordered.types import FrozenList

from checks.core.cargo import (
    CargoPackage,
    core_packages,
    manifest_of,
    metadata_at,
    metadata_document,
    relative,
    target_kinds,
)
from checks.core.values import Inputs, Outcome, Request, listing

if TYPE_CHECKING:
    from collections.abc import Sequence

LAYER = "package.metadata.standards.layer"
USE = f'fix: set {LAYER} to "core" or "shell"'
CORELESS = (
    "has binaries but no no_std library to hold the pure core; fix: add a"
    " `#![no_std]` library package for the core, or set"
    f' {LAYER} = "shell" on this package'
)


def manifest(root: str, package: CargoPackage) -> str:
    return relative(manifest_of(package), root)


def layer_issues(
    root: str, packages: Sequence[CargoPackage]
) -> FrozenList[str]:
    return FrozenList(
        f"{manifest(root, package)}: {LAYER} is {problem}; {USE}"
        for package in packages
        if (problem := package.layer_problem) is not None
    )


def request(arguments: Sequence[str], _inputs: Inputs) -> Request:
    metadata, *_ = arguments
    return Request(
        FrozenList((metadata,)),
        documents=FrozenList((metadata_document(metadata),)),
    )


def run(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    metadata_path, *_ = arguments
    metadata = metadata_at(inputs, metadata_path)
    root = metadata.root
    packages = metadata.packages
    libraries = FrozenList(package.name for package in core_packages(packages))
    coreless = FrozenList(
        f"{manifest(root, package)}: {CORELESS}"
        for package in packages
        if not libraries
        and "bin" in target_kinds(package)
        and not package.shell
    )
    issues = (*layer_issues(root, packages), *coreless)
    if issues:
        return Outcome(FrozenList(issues), 1)
    return listing(libraries)
