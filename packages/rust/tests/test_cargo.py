import json
lazy from collections.abc import Mapping, Sequence

import pytest
from checks.base.schema import InvalidInputError
from checks.base.values import reach
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from standards_rust.gates.rust import read_metadata
from standards_rust.rules.cargo import (
    Artifact,
    CargoMetadata,
    CargoPackage,
    Package,
    Resolved,
    Target,
    closure,
    dependencies,
    dependents,
    library_of,
    owned,
    owner,
    relative,
    workspace,
)
from tests.texts import cargo_records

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


def members() -> FrozenList[Package]:
    return workspace(read_metadata(METADATA))


def test_workspace_reads_members_and_their_path_dependencies() -> None:
    assert members()[:2] == (
        Package("proto", "crates/proto"),
        Package("client", "crates/client", FrozenList(("proto",))),
    )
    daemon = next(package for package in members() if package.name == "daemon")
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
    assert dependents(FrozenOrderedSet(("home",)), members()) == (
        FrozenOrderedSet(("home", "daemon", "conductord"))
    )
    assert dependents(FrozenOrderedSet(("conductord",)), members()) == (
        FrozenOrderedSet(("conductord",))
    )


def test_dependencies_close_over_dependencies_in_order() -> None:
    assert dependencies(FrozenOrderedSet(("conductord",)), members()) == (
        FrozenOrderedSet(("conductord", "daemon", "home", "client", "proto"))
    )
    assert dependencies(FrozenOrderedSet(("proto",)), members()) == (
        FrozenOrderedSet(("proto",))
    )


def test_owned_files_are_every_file_in_a_package_s_folder() -> None:
    assert owned("crates/home/src/lib.rs", members()) == "home"
    assert owned("crates/home/README.md", members()) == "home"
    assert owned("crates/home/Cargo.toml", members()) == "home"
    assert owned("crates/home/src/flow/test-flow.toml", members()) == "home"
    assert not owned("tools/check.sh", members())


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
    with pytest.raises(InvalidInputError, match="packages"):
        _ = read_metadata('{"packages":[{"name":42}]}')


def test_recognized_cargo_record_rejects_wrong_field_type() -> None:
    line = '{"reason":"compiler-artifact","manifest_path":42}'
    with pytest.raises(InvalidInputError, match="manifest_path"):
        _ = tuple(cargo_records((line,)))


def node(
    identity: str, *edges: FrozenList[str | None], features: Sequence[str] = ()
) -> Mapping[str, object]:
    return {
        "id": identity,
        "features": list(features),
        "deps": [
            {"pkg": target, "dep_kinds": [{"kind": kind, "target": None}]}
            for target, kind in edges
        ],
    }


def local_id(name: str) -> str:
    return f"path+file:///work/crates/{name}#0.1.0"


def local(name: str) -> Mapping[str, object]:
    return {
        "name": name,
        "id": local_id(name),
        "version": "0.1.0",
        "source": None,
        "manifest_path": f"/work/crates/{name}/Cargo.toml",
    }


REGISTRY = "registry+https://github.com/rust-lang/crates.io-index"
SERDE_ID = f"{REGISTRY}#serde@1.0.0"
SERDE = FrozenOrderedDict((
    ("name", "serde"),
    ("id", SERDE_ID),
    ("version", "1.0.0"),
    ("source", REGISTRY),
    ("manifest_path", "/home/.cargo/registry/serde-1.0.0/Cargo.toml"),
))


def resolved() -> CargoMetadata:
    return read_metadata(
        json.dumps({
            "workspace_root": "/work",
            "workspace_members": [
                local_id(name)
                for name in ("app", "model", "vectors", "generate")
            ],
            "packages": [
                local("app"),
                local("model"),
                local("vectors"),
                local("generate"),
                dict(SERDE),
            ],
            "resolve": {
                "nodes": [
                    node(
                        local_id("app"),
                        FrozenList((local_id("model"), None)),
                        FrozenList((local_id("vectors"), "dev")),
                        FrozenList((local_id("generate"), "build")),
                    ),
                    node(local_id("model"), FrozenList((SERDE_ID, None))),
                    node(
                        local_id("vectors"),
                        FrozenList((local_id("model"), None)),
                    ),
                    node(local_id("generate")),
                    node(SERDE_ID, features=("derive", "std")),
                ]
            },
        })
    )


def test_normal_and_build_closure_leaves_out_dev_dependencies() -> None:
    reached = closure(
        resolved(),
        FrozenOrderedSet(("app",)),
        FrozenOrderedSet(("normal", "build")),
    )
    assert FrozenList(package.name for package in reached) == (
        "app",
        "model",
        "generate",
        "serde",
    )
    assert FrozenList(package.path for package in reached) == (
        "crates/app",
        "crates/model",
        "crates/generate",
        None,
    )


def test_an_external_package_keeps_its_source_and_resolved_features() -> None:
    serde = resolved().graph.get(SERDE_ID)
    assert serde is not None
    assert serde == Resolved(
        SERDE_ID,
        "serde",
        "1.0.0",
        REGISTRY,
        None,
        FrozenList(("derive", "std")),
        serde.edges,
    )
    assert not serde.edges


def test_dev_edges_join_the_closure_when_asked_for() -> None:
    reached = closure(
        resolved(),
        FrozenOrderedSet(("app",)),
        FrozenOrderedSet(("normal", "dev")),
    )
    assert FrozenList(package.name for package in reached) == (
        "app",
        "model",
        "vectors",
        "serde",
    )


def test_metadata_without_dependencies_has_an_empty_graph() -> None:
    assert not read_metadata(METADATA).graph
    assert not closure(
        read_metadata(METADATA),
        FrozenOrderedSet(("app",)),
        FrozenOrderedSet(("normal",)),
    )


def test_a_resolved_node_without_its_package_is_rejected() -> None:
    with pytest.raises(
        InvalidInputError,
        match=r"^Cargo metadata for lost needs its package entry$",
    ):
        _ = read_metadata(
            json.dumps({"packages": [], "resolve": {"nodes": [node("lost")]}})
        )


def test_only_workspace_members_root_a_closure() -> None:
    outside = {
        "name": "app",
        "id": "path+file:///vendor/app#0.1.0",
        "version": "0.1.0",
        "source": None,
        "manifest_path": "/vendor/app/Cargo.toml",
    }
    metadata = read_metadata(
        json.dumps({
            "workspace_root": "/work",
            "workspace_members": [],
            "packages": [outside],
            "resolve": {"nodes": [node("path+file:///vendor/app#0.1.0")]},
        })
    )
    assert not closure(
        metadata, FrozenOrderedSet(("app",)), FrozenOrderedSet(("normal",))
    )


def test_a_package_without_a_version_resolves_to_an_empty_one() -> None:
    bare = {"name": "bare", "id": "bare-id", "source": None}
    metadata = read_metadata(
        json.dumps({
            "workspace_root": "/work",
            "packages": [bare],
            "resolve": {"nodes": [node("bare-id")]},
        })
    )
    assert metadata.graph.get("bare-id") == Resolved(
        "bare-id", "bare", "", None, None, FrozenList(), FrozenOrderedDict()
    )


def test_a_member_without_a_manifest_path_is_rejected() -> None:
    with pytest.raises(
        InvalidInputError,
        match=r"^Cargo metadata for lost needs a manifest path$",
    ):
        _ = workspace(read_metadata('{"packages":[{"name":"lost"}]}'))


def test_a_library_target_without_a_source_path_is_rejected() -> None:
    package = CargoPackage(
        "lost",
        "/work/Cargo.toml",
        FrozenList((Target("lost", None, FrozenList(("lib",))),)),
        FrozenList(),
        shell=False,
        layer_problem=None,
    )
    with pytest.raises(
        InvalidInputError,
        match=r"^Cargo metadata for lost needs a target source path$",
    ):
        _ = tuple(library_of(package, "/work"))
