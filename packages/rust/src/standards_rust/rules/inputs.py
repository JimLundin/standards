from dataclasses import dataclass
lazy from collections.abc import Container, Sequence

from checks.base.values import any_match
from ordered.types import FrozenOrderedSet
lazy from checks.base.git_index import File

from standards_rust.rules.cargo import owned, relative
lazy from standards_rust.rules.cargo import CargoMetadata, Package


@dataclass(frozen=True, slots=True)
class Reads:
    inputs: Sequence[str]
    unread: Sequence[str]
    shared: Sequence[str]


def unresolved(
    file: File,
    targets: Container[str | None],
    packages: Sequence[Package],
    reads: Reads,
) -> bool:
    return file.mode not in {"100644", "100755"} and (
        file.mode != "120000"
        or file.path in targets
        or bool(owned(file.path, packages))
        or any_match(file.path, reads.inputs)
        or any_match(file.path, reads.shared)
        or not any_match(file.path, reads.unread)
    )


def suite_files(
    files: Sequence[File],
    metadata: CargoMetadata,
    packages: Sequence[Package],
    globs: Sequence[str],
    reads: Reads,
) -> FrozenOrderedSet[str]:
    if not globs or not metadata.packages or not metadata.root:
        return FrozenOrderedSet()
    listed = FrozenOrderedSet(file.path for file in files)
    targets = FrozenOrderedSet(
        relative(target.source, metadata.root) if target.source else None
        for package in metadata.packages
        for target in package.targets
    )
    if targets - listed or any(
        unresolved(file, targets, packages, reads) for file in files
    ):
        return FrozenOrderedSet()
    return FrozenOrderedSet(
        file.path
        for file in files
        if any_match(file.path, globs)
        and file.path not in targets
        and not any_match(file.path, reads.inputs)
        and not any_match(file.path, reads.shared)
    )
