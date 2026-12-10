from typing import Final
lazy from collections.abc import Sequence

import pytest
from checks.base.git_index import File
from standards_runtime.collections import FrozenList

from standards_rust.rules.cargo import (
    CargoMetadata,
    CargoPackage,
    Package,
    Target,
)
from standards_rust.rules.inputs import Reads, suite_files, unresolved

LIBRARY: Final = "crates/core/src/lib.rs"
PACKAGES: Final = (Package(name="core", path="crates/core"),)
OUTSIDE: Final = "outside/lib.rs"
READS: Final = Reads(
    inputs=("inputs/**",),
    unread=("links/**", "**/alias", OUTSIDE),
    shared=("shared/**",),
)


def blob(mode: str) -> str:
    return f"{mode} 0123456789abcdef"


def package(source: str | None) -> CargoPackage:
    return CargoPackage(
        name="core",
        manifest="/work/crates/core/Cargo.toml",
        targets=FrozenList((
            Target(name="core", source=source, kinds=FrozenList(("lib",))),
        )),
        dependency_paths=FrozenList(),
        shell=False,
        layer_problem=None,
    )


METADATA: Final = CargoMetadata(
    root="/work",
    target_directory=None,
    packages=FrozenList((package(f"/work/{LIBRARY}"),)),
)


@pytest.mark.parametrize(
    ("path", "mode", "expected"),
    FrozenList((
        ("links/plain", "100644", False),
        ("links/script", "100755", False),
        ("links/module", "160000", True),
        ("links/unread", "120000", False),
        ("elsewhere", "120000", True),
        (OUTSIDE, "120000", True),
        ("crates/core/links/alias", "120000", True),
        ("inputs/links/alias", "120000", True),
        ("shared/links/alias", "120000", True),
    )),
)
def test_only_regular_files_and_unread_links_resolve(
    path: str, mode: str, *, expected: bool
) -> None:
    file = File(path=path, blob=blob(mode))
    assert (
        unresolved(
            file, targets=(LIBRARY, OUTSIDE), packages=PACKAGES, reads=READS
        )
        is expected
    )


def suite(*paths: str, metadata: CargoMetadata = METADATA) -> FrozenList[str]:
    files = FrozenList(File(path=path, blob=blob("100644")) for path in paths)
    return FrozenList(
        suite_files(
            files,
            metadata=metadata,
            packages=PACKAGES,
            globs=("**/*.rs", "**/*.toml"),
            reads=READS,
        )
    )


def test_suite_files_leave_out_targets_inputs_and_shared_files() -> None:
    assert suite(
        LIBRARY,
        "crates/core/tests/flow.rs",
        "inputs/data.toml",
        "shared/data.toml",
        "README.md",
    ) == ("crates/core/tests/flow.rs",)


def test_suite_files_are_none_when_a_target_is_not_listed() -> None:
    assert not suite("crates/core/tests/flow.rs")


def test_suite_files_are_none_when_a_target_has_no_source() -> None:
    metadata = CargoMetadata(
        root="/work",
        target_directory=None,
        packages=FrozenList((package(None),)),
    )
    assert not suite(LIBRARY, "crates/core/tests/flow.rs", metadata=metadata)


def test_suite_files_are_none_when_a_file_is_unresolved() -> None:
    files = (
        File(path=LIBRARY, blob=blob("100644")),
        File(path="crates/core/tests/flow.rs", blob=blob("100644")),
        File(path="vendor", blob=blob("160000")),
    )
    assert not suite_files(
        files,
        metadata=METADATA,
        packages=PACKAGES,
        globs=("**/*.rs",),
        reads=READS,
    )


@pytest.mark.parametrize(
    ("metadata", "globs"),
    FrozenList((
        (METADATA, ()),
        (
            CargoMetadata(
                root="/work", target_directory=None, packages=FrozenList()
            ),
            ("**/*.rs",),
        ),
        (
            CargoMetadata(
                root="", target_directory=None, packages=METADATA.packages
            ),
            ("**/*.rs",),
        ),
    )),
)
def test_suite_files_need_globs_packages_and_a_root(
    metadata: CargoMetadata, globs: Sequence[str]
) -> None:
    files = (
        File(path=LIBRARY, blob=blob("100644")),
        File(path="crates/core/tests/flow.rs", blob=blob("100644")),
    )
    assert not suite_files(
        files, metadata=metadata, packages=PACKAGES, globs=globs, reads=READS
    )


def test_an_unread_link_leaves_the_suite_files() -> None:
    files = (
        File(path=LIBRARY, blob=blob("100644")),
        File(path="crates/core/tests/flow.rs", blob=blob("100644")),
        File(path="links/data", blob=blob("120000")),
    )
    found = suite_files(
        files,
        metadata=METADATA,
        packages=PACKAGES,
        globs=("**/*.rs",),
        reads=READS,
    )
    assert FrozenList(found) == ("crates/core/tests/flow.rs",)
