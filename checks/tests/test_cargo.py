import json
lazy from collections.abc import Mapping

import pytest
from ordered import FrozenList, FrozenOrderedSet

from checks.core.cargo import (
    Artifact,
    Package,
    cargo_records,
    dependencies,
    dependents,
    owned,
    owner,
    reach,
    read_metadata,
    relative,
    workspace,
)
from checks.core.decoding import DecodeError

ROOT = "C:\\work"


def member(
    name: str, *dependencies: str, path: str = ""
) -> Mapping[str, object]:
    folder = path or f"crates\\{name}"
    return {
        "name": name,
        "manifest_path": f"{ROOT}\\{folder}\\Cargo.toml",
        "dependencies": [
            {"name": "serde", "path": None},
            *(
                {"name": dependency, "path": f"{ROOT}\\crates\\{dependency}"}
                for dependency in dependencies
            ),
        ],
    }


METADATA = json.dumps({
    "workspace_root": ROOT,
    "packages": [
        member("proto"),
        member("client", "proto"),
        member("home", "proto"),
        member("daemon", "home", "client"),
        member("conductord", "daemon"),
        member("app", "client"),
    ],
})
PACKAGES = workspace(read_metadata(METADATA))


def test_workspace_reads_members_and_their_path_dependencies() -> None:
    assert PACKAGES[:2] == (
        Package("proto", "crates/proto"),
        Package("client", "crates/client", FrozenList(("proto",))),
    )
    daemon = next(package for package in PACKAGES if package.name == "daemon")
    assert daemon.dependencies == ("home", "client")


def test_a_root_package_and_an_outside_member() -> None:
    metadata = {
        "workspace_root": "/work",
        "packages": [
            {"name": "root", "manifest_path": "/work/Cargo.toml"},
            {"name": "far", "manifest_path": "/elsewhere/far/Cargo.toml"},
        ],
    }
    packages = workspace(read_metadata(json.dumps(metadata)))
    assert packages == (Package("root", ""), Package("far", "/elsewhere/far"))
    root, far = packages
    assert owner("src/main.rs", (root, far)) == root
    assert owner("crates/x/src/lib.rs", (root, Package("x", "crates/x"))) == (
        Package("x", "crates/x")
    )
    assert owner("src/main.rs", (far,)) is None


def test_dependents_close_over_reverse_dependencies_in_order() -> None:
    assert dependents(FrozenOrderedSet(("home",)), PACKAGES) == (
        FrozenOrderedSet(("home", "daemon", "conductord"))
    )
    assert dependents(FrozenOrderedSet(("conductord",)), PACKAGES) == (
        FrozenOrderedSet(("conductord",))
    )


def test_dependencies_close_over_dependencies_in_order() -> None:
    assert dependencies(FrozenOrderedSet(("conductord",)), PACKAGES) == (
        FrozenOrderedSet(("conductord", "daemon", "home", "client", "proto"))
    )
    assert dependencies(FrozenOrderedSet(("proto",)), PACKAGES) == (
        FrozenOrderedSet(("proto",))
    )


def test_owned_files_are_every_file_in_a_package_s_folder() -> None:
    assert owned("crates/home/src/lib.rs", PACKAGES) == "home"
    assert owned("crates/home/README.md", PACKAGES) == "home"
    assert owned("crates/home/Cargo.toml", PACKAGES) == "home"
    assert owned("crates/home/src/flow/test-flow.toml", PACKAGES) == "home"
    assert not owned("tools/check.sh", PACKAGES)


def test_reach_follows_edges_and_keeps_names_without_any() -> None:
    edges = {"a": ("b",), "b": ("c", "a")}
    assert reach(FrozenOrderedSet(("a",)), edges) == FrozenOrderedSet((
        "a",
        "b",
        "c",
    ))
    assert reach(FrozenOrderedSet(("x",)), edges) == FrozenOrderedSet(("x",))


def test_relative_is_empty_at_the_root_and_whole_outside_it() -> None:
    assert relative("C:\\work\\src\\lib.rs", "C:\\work") == "src/lib.rs"
    assert not relative("/work/", "/work")
    assert relative("/elsewhere/x.rs", "/work") == "/elsewhere/x.rs"


def test_cargo_records_accept_artifacts_amid_mixed_output() -> None:
    lines = (
        "    Checking core v0.1.0",
        "{tool output}",
        '{"reason":"build-finished","success":true}',
        '  {"reason":"compiler-artifact","manifest_path":"/work/Cargo.toml","target":{"kind":["lib"]}}',
    )
    assert FrozenList(cargo_records(lines)) == (Artifact("/work/Cargo.toml"),)


def test_cargo_metadata_rejects_a_package_with_a_non_string_name() -> None:
    with pytest.raises(DecodeError, match="packages"):
        _ = read_metadata('{"packages":[{"name":42}]}')


def test_recognized_cargo_record_rejects_wrong_field_type() -> None:
    line = '{"reason":"compiler-artifact","manifest_path":42}'
    with pytest.raises(DecodeError, match="manifest_path"):
        _ = tuple(cargo_records((line,)))
