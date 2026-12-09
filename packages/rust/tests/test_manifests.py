from typing import Final
lazy from collections.abc import Mapping
lazy from pathlib import Path

from checks.base.schema import Malformed
from checks.base.values import required
from standards_runtime.ordered import FrozenList
from standards_testkit.worktrees import write

from standards_rust.gates.manifests import described
from standards_rust.rules.cargo import (
    CargoDependency,
    MetadataPayload,
    PackageMetadata,
    PackagePayload,
    StandardsMetadata,
    TargetPayload,
)

WORKSPACE: Final = """\
[workspace]
members = ["crates/*", "tool"]

[workspace.dependencies]
shared = { path = "crates/shared" }
serde = "1"

[workspace.package]
publish = false
"""
APP: Final = """\
[package]
name = "my-app"
publish = { workspace = true }

[package.metadata.standards]
layer = "shell"

[[bin]]
name = "extra"
path = "cli/extra.rs"

[[bin]]
name = "second"

[[bin]]
name = "renamed"
path = "src/main.rs"

[dependencies]
shared = { workspace = true }
serde = { workspace = true }
local = { path = "../local" }
named = "2"

[dev-dependencies]
helper = { path = "../../helper", version = "1" }

[target.'cfg(unix)'.build-dependencies]
unix = { path = "../unix" }
"""


def packaged(tmp_path: Path, **environment: str) -> MetadataPayload:
    found = described(str(tmp_path), environment=environment)
    assert isinstance(found, MetadataPayload)
    return found


def by_name(found: MetadataPayload) -> Mapping[str, PackagePayload]:
    return {package.name: package for package in found.packages}


def test_a_folder_without_a_manifest_is_described_by_nothing(
    tmp_path: Path,
) -> None:
    assert described(str(tmp_path), environment={}) is None


def test_an_unreadable_manifest_is_malformed(tmp_path: Path) -> None:
    write(tmp_path, files={"Cargo.toml": "not toml ["})
    assert isinstance(described(str(tmp_path), environment={}), Malformed)
    write(tmp_path, files={"Cargo.toml": "[package]\nversion = '1'\n"})
    found = described(str(tmp_path), environment={})
    assert isinstance(found, Malformed)
    assert "names no package" in found.message


def test_a_lone_package_is_its_own_workspace_with_its_targets(
    tmp_path: Path,
) -> None:
    write(
        tmp_path,
        files={
            "Cargo.toml": '[package]\nname = "solo-crate"\n',
            "src/lib.rs": "",
            "src/main.rs": "",
            "src/bin/tool.rs": "",
            "src/bin/nested/main.rs": "",
            "src/bin/notes.txt": "",
            "tests/it.rs": "",
            "examples/demo/main.rs": "",
            "benches/speed.rs": "",
            "build.rs": "",
        },
    )
    found = packaged(tmp_path)
    root = tmp_path.as_posix()
    assert (found.workspace_root, found.target_directory) == (
        root,
        f"{root}/target",
    )
    (package,) = found.packages
    assert package.manifest_path == f"{root}/Cargo.toml"
    assert (package.metadata, package.publish, package.dependencies) == (
        None,
        None,
        (),
    )
    assert package.targets == (
        TargetPayload("solo_crate", f"{root}/src/lib.rs", ("lib",)),
        TargetPayload("solo-crate", f"{root}/src/main.rs", ("bin",)),
        TargetPayload("nested", f"{root}/src/bin/nested/main.rs", ("bin",)),
        TargetPayload("tool", f"{root}/src/bin/tool.rs", ("bin",)),
        TargetPayload("demo", f"{root}/examples/demo/main.rs", ("example",)),
        TargetPayload("it", f"{root}/tests/it.rs", ("test",)),
        TargetPayload("speed", f"{root}/benches/speed.rs", ("bench",)),
        TargetPayload(
            "build-script-build", f"{root}/build.rs", ("custom-build",)
        ),
    )


def test_a_manifest_can_name_and_turn_off_its_targets(tmp_path: Path) -> None:
    write(
        tmp_path,
        files={
            "Cargo.toml": (
                '[package]\nname = "p"\nautobins = false\nautotests = false\n'
                'build = "gen.rs"\n[lib]\nname = "core_lib"\npath = "x.rs"\n'
                'crate-type = ["rlib", "cdylib"]\n[[test]]\nname = "it"\n'
                '[[example]]\npath = "examples/show.rs"\nproc-macro = true\n'
            ),
            "src/main.rs": "",
            "tests/other.rs": "",
        },
    )
    found = packaged(tmp_path, CARGO_TARGET_DIR="out")
    root = tmp_path.as_posix()
    assert found.target_directory == f"{root}/out"
    (package,) = found.packages
    assert package.targets == (
        TargetPayload("core_lib", f"{root}/x.rs", ("rlib", "cdylib")),
        TargetPayload("show", f"{root}/examples/show.rs", ("proc-macro",)),
        TargetPayload("it", f"{root}/tests/it.rs", ("test",)),
        TargetPayload(
            "build-script-build", f"{root}/gen.rs", ("custom-build",)
        ),
    )
    write(
        tmp_path,
        files={
            "Cargo.toml": '[package]\nname = "p"\nautolib = false\nbuild = false\n'
        },
    )
    write(tmp_path, files={"src/lib.rs": "", "build.rs": ""})
    (bare,) = packaged(tmp_path).packages
    assert bare.targets == (
        TargetPayload("p", f"{root}/src/main.rs", ("bin",)),
        TargetPayload("other", f"{root}/tests/other.rs", ("test",)),
    )


def test_a_workspace_lists_its_members_with_their_path_dependencies(
    tmp_path: Path,
) -> None:
    write(
        tmp_path,
        files={
            "Cargo.toml": WORKSPACE,
            "crates/app/Cargo.toml": APP,
            "crates/app/cli/extra.rs": "",
            "crates/app/src/main.rs": "",
            "crates/shared/Cargo.toml": (
                '[package]\nname = "shared"\npublish = ["mine"]\n'
                "[package.metadata.standards]\n"
            ),
            "crates/notes/README.md": "",
            "tool/Cargo.toml": '[package]\nname = "tool"\npublish = false\n',
        },
    )
    root = tmp_path.as_posix()
    packages = by_name(packaged(tmp_path))
    assert FrozenList(packages) == ("my-app", "shared", "tool")
    app = required(packages, key="my-app")
    assert app.metadata == PackageMetadata(StandardsMetadata("shell"))
    assert app.publish == ()
    assert app.dependencies == (
        CargoDependency(f"{root}/crates/shared"),
        CargoDependency(f"{root}/crates/local"),
        CargoDependency(f"{root}/helper"),
        CargoDependency(f"{root}/crates/unix"),
    )
    assert app.targets == (
        TargetPayload("extra", f"{root}/crates/app/cli/extra.rs", ("bin",)),
        TargetPayload(
            "second", f"{root}/crates/app/src/bin/second.rs", ("bin",)
        ),
        TargetPayload("renamed", f"{root}/crates/app/src/main.rs", ("bin",)),
    )
    shared = required(packages, key="shared")
    assert shared.metadata == PackageMetadata(StandardsMetadata(None))
    assert FrozenList(shared.publish or ()) == ("mine",)
    assert required(packages, key="tool").publish == ()
