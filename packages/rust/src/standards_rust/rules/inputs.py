from pathlib import PurePosixPath
from typing import Final, final
lazy from collections.abc import Container, Mapping, Sequence

from checks.base.exceptions import EXCEPTIONS, unused_by_name
from checks.base.values import any_match
from checks.plan import digests
from checks.plan.command_checks import CHECKS_TOML, owned_by_command_checks
from std.collections import FrozenList, FrozenOrderedDict, FrozenOrderedSet
from std.record import record
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.git_index import File
lazy from checks.base.globs import Glob
lazy from checks.plan.command_checks import CommandChecks

from standards_rust.rules.cargo import owned, relative
lazy from standards_rust.rules.cargo import CargoMetadata, Package


@final
@record
class Reads:
    inputs: Sequence[str]
    unread: Sequence[str]
    shared: Sequence[Glob]

    def claims(self, path: str) -> bool:
        return any_match(path, globs=self.inputs) or any(
            glob.matches(PurePosixPath(path)) for glob in self.shared
        )


def unresolved(
    file: File,
    *,
    targets: Container[str],
    packages: Sequence[Package],
    reads: Reads,
) -> bool:
    return file.mode not in {"100644", "100755"} and (
        file.mode != "120000"
        or file.path in targets
        or bool(owned(file.path, packages=packages))
        or reads.claims(file.path)
        or not any_match(file.path, globs=reads.unread)
    )


def command_check_files(
    files: Sequence[File],
    *,
    metadata: CargoMetadata,
    packages: Sequence[Package],
    globs: Sequence[str],
    reads: Reads,
) -> FrozenOrderedSet[str]:
    if not globs or not metadata.packages or not metadata.root:
        return FrozenOrderedSet()
    listed = FrozenOrderedSet(file.path for file in files)
    targets = FrozenOrderedSet(
        relative(target.source, root=metadata.root)
        for package in metadata.packages
        for target in package.targets
    )
    if targets - listed or any(
        unresolved(file, targets=targets, packages=packages, reads=reads)
        for file in files
    ):
        return FrozenOrderedSet()
    return (
        FrozenOrderedSet(
            file.path
            for file in files
            if any_match(file.path, globs=globs) and not reads.claims(file.path)
        )
        - targets
    )


RUST_INPUTS: Final = FrozenList((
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
    CHECKS_TOML,
))


@final
@record
class ProjectFiles:
    rust_inputs: Sequence[File]
    shared: Sequence[Glob]
    packages: Mapping[str, str]


def package_inputs(
    files: Sequence[File],
    *,
    packages: Sequence[Package],
    command_check_owned: Container[str],
) -> FrozenOrderedDict[str, str]:
    return digests.package_inputs(
        files,
        owners=FrozenOrderedDict(
            (file.path, owned(file.path, packages=packages)) for file in files
        ),
        edges=FrozenOrderedDict(
            (package.name, package.dependencies) for package in packages
        ),
        excluded=command_check_owned,
    )


def workspace_files(
    files: Sequence[File],
    *,
    metadata: CargoMetadata,
    packages: Sequence[Package],
    loaded: CommandChecks,
    exceptions: Exceptions,
) -> ProjectFiles:
    shared = FrozenList(
        entry.path for entry in unused_by_name(exceptions.entries)
    )
    exclusive = command_check_files(
        files,
        metadata=metadata,
        packages=packages,
        globs=owned_by_command_checks(loaded),
        reads=Reads(
            inputs=RUST_INPUTS, unread=digests.READ_BY_NO_CHECK, shared=shared
        ),
    )
    return ProjectFiles(
        rust_inputs=FrozenList(
            file
            for file in files
            if file.path not in exclusive or owned(file.path, packages=packages)
        ),
        shared=shared,
        packages=package_inputs(
            files, packages=packages, command_check_owned=exclusive
        ),
    )
