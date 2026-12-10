from dataclasses import field
from typing import Final, assert_never, final
lazy from collections.abc import Iterator, Sequence

from checks.base.schema import Malformed
from checks.base.values import Outcome, listing
from standards_runtime.collections import FrozenList
from standards_runtime.records import record
from standards_runtime.results import Err, Ok, Result, collected

from standards_rust.rules.cargo import (
    CargoPackage,
    Complete,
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


def issue(root: str, *, package: CargoPackage, problem: str) -> Complete[str]:
    path = manifest_of(package)
    if isinstance(path, Err):
        return path
    return Ok(value=f"{relative(path.value, root=root)}: {problem}")


def layer_issues(
    root: str, *, packages: Sequence[CargoPackage]
) -> Iterator[Complete[str]]:
    return (
        issue(root, package=package, problem=f"{LAYER} is {problem}; {USE}")
        for package in packages
        if (problem := package.layer_problem) is not None
    )


def coreless_issues(
    root: str, *, packages: Sequence[CargoPackage]
) -> Iterator[Complete[str]]:
    return (
        issue(root, package=package, problem=CORELESS)
        for package in packages
        if "bin" in target_kinds(package) and not package.shell
    )


def judged(libraries: Sequence[str], *, issues: Sequence[str]) -> Outcome:
    if issues:
        return Outcome(lines=FrozenList(issues), status=1)
    return listing(libraries)


def run(
    document: Result[MetadataPayload, Malformed] | None,
) -> Result[Outcome, Malformed] | Complete[Outcome]:
    metadata = metadata_of(document)
    if isinstance(metadata, Err):
        return metadata
    root = metadata.value.root
    packages = metadata.value.packages
    libraries = FrozenList(package.name for package in core_packages(packages))
    coreless = collected(
        () if libraries else coreless_issues(root, packages=packages)
    )
    if isinstance(coreless, Err):
        return coreless
    issues = collected(layer_issues(root, packages=packages))
    if isinstance(issues, Err):
        return issues
    return Ok(value=judged(libraries, issues=(*issues.value, *coreless.value)))


@final
@record
class Layers:
    libraries: FrozenList[str] = field(default_factory=FrozenList)
    problem: str | None = None


def layered(document: Result[MetadataPayload, Malformed] | None) -> Layers:
    if document is None:
        return Layers(problem=UNLISTED)
    match checked := run(document):
        case Ok(value=outcome) if outcome.status:
            return Layers(problem="\n".join(outcome.lines) or UNLISTED)
        case Ok(value=outcome):
            return Layers(libraries=FrozenList(outcome.lines))
        case Err(error=refused):
            return Layers(problem=f"core-libraries: {refused.message}")
        case _:
            assert_never(checked)
