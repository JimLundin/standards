from json import dumps
from typing import Final
lazy from collections.abc import Mapping, Sequence

import pytest
from checks.base.schema import Malformed
from checks.base.values import reach
from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
from standards_runtime.results import Err

from standards_rust.rules import cargo
from standards_rust.rules.cargo import (
    Artifact,
    CargoPackage,
    IncompleteMetadata,
    Package,
    PackagePayload,
    Target,
    dependencies,
    dependents,
    library_of,
    metadata_of,
    owned,
    owner,
    package_of,
    relative,
)
from standards_rust.rules.cargo import workspace as checked_workspace
from tests.texts import (
    cargo_known,
    cargo_records,
    metadata,
    read_metadata,
    workspace,
)

ROOT: Final = "C:\\work"


def member(
    name: str, *dependencies: str, path: str = ""
) -> Mapping[str, object]:
    folder = path or f"crates\\{name}"
    return FrozenOrderedDict({
        "name": name,
        "manifest_path": f"{ROOT}\\{folder}\\Cargo.toml",
        "dependencies": FrozenList((
            FrozenOrderedDict({"name": "serde", "path": None}),
            *(
                FrozenOrderedDict({
                    "name": dependency,
                    "path": f"{ROOT}\\crates\\{dependency}",
                })
                for dependency in dependencies
            ),
        )),
    })


METADATA: Final = dumps(
    FrozenOrderedDict({
        "workspace_root": ROOT,
        "packages": FrozenList((
            member("proto"),
            member("client", "proto"),
            member("home", "proto"),
            member("daemon", "home", "client"),
            member("conductord", "daemon"),
            member("app", "client"),
        )),
    }),
    default=dict,
)


def members() -> FrozenList[Package]:
    return workspace(read_metadata(METADATA))


def test_workspace_reads_members_and_their_path_dependencies() -> None:
    assert members()[:2] == (
        Package(name="proto", path="crates/proto"),
        Package(
            name="client",
            path="crates/client",
            dependencies=FrozenList(("proto",)),
        ),
    )
    daemon = next(package for package in members() if package.name == "daemon")
    assert daemon.dependencies == ("home", "client")


def test_a_root_package_and_an_outside_member() -> None:
    metadata = FrozenOrderedDict({
        "workspace_root": "/work",
        "packages": FrozenList((
            FrozenOrderedDict({
                "name": "root",
                "manifest_path": "/work/Cargo.toml",
            }),
            FrozenOrderedDict({
                "name": "far",
                "manifest_path": "/elsewhere/far/Cargo.toml",
            }),
        )),
    })
    packages = workspace(read_metadata(dumps(metadata, default=dict)))
    assert packages == (
        Package(name="root", path=""),
        Package(name="far", path="/elsewhere/far"),
    )
    root, far = packages
    assert owner("src/main.rs", packages=(root, far)) == root
    assert owner(
        "crates/x/src/lib.rs",
        packages=(root, Package(name="x", path="crates/x")),
    ) == (Package(name="x", path="crates/x"))
    assert owner("src/main.rs", packages=(far,)) is None


def test_dependents_close_over_reverse_dependencies_in_order() -> None:
    assert dependents(FrozenOrderedSet(("home",)), packages=members()) == (
        FrozenOrderedSet(("home", "daemon", "conductord"))
    )
    assert dependents(
        FrozenOrderedSet(("conductord",)), packages=members()
    ) == (FrozenOrderedSet(("conductord",)))


def test_dependencies_close_over_dependencies_in_order() -> None:
    assert dependencies(
        FrozenOrderedSet(("conductord",)), packages=members()
    ) == (FrozenOrderedSet(("conductord", "daemon", "home", "client", "proto")))
    assert dependencies(FrozenOrderedSet(("proto",)), packages=members()) == (
        FrozenOrderedSet(("proto",))
    )


def test_owned_files_are_every_file_in_a_package_s_folder() -> None:
    assert owned("crates/home/src/lib.rs", packages=members()) == "home"
    assert owned("crates/home/README.md", packages=members()) == "home"
    assert owned("crates/home/Cargo.toml", packages=members()) == "home"
    assert (
        owned("crates/home/src/flow/test-flow.toml", packages=members())
        == "home"
    )
    assert not owned("tools/check.sh", packages=members())


def test_reach_follows_edges_and_keeps_names_without_any() -> None:
    edges = FrozenOrderedDict({"a": ("b",), "b": ("c", "a")})
    assert reach(FrozenOrderedSet(("a",)), edges=edges) == FrozenOrderedSet((
        "a",
        "b",
        "c",
    ))
    assert reach(FrozenOrderedSet(("x",)), edges=edges) == FrozenOrderedSet((
        "x",
    ))


def test_relative_is_empty_at_the_root_and_whole_outside_it() -> None:
    assert relative("C:\\work\\src\\lib.rs", root="C:\\work") == "src/lib.rs"
    assert not relative("/work/", root="/work")
    assert relative("/elsewhere/x.rs", root="/work") == "/elsewhere/x.rs"


def test_cargo_records_accept_artifacts_amid_mixed_output() -> None:
    lines = (
        "    Checking core v0.1.0",
        "{tool output}",
        '{"reason":"build-finished","success":true}',
        '  {"reason":"compiler-artifact","manifest_path":"/work/Cargo.toml","target":{"kind":["lib"]}}',
    )
    assert FrozenList(cargo_records(lines)) == (
        Artifact(manifest_path="/work/Cargo.toml"),
    )


def test_cargo_metadata_rejects_a_package_with_a_non_string_name() -> None:
    found = metadata_of(metadata('{"packages":[{"name":42}]}'))
    assert isinstance(found, Malformed)
    assert "packages" in found.message


def test_recognized_cargo_record_rejects_wrong_field_type() -> None:
    line = '{"reason":"compiler-artifact","manifest_path":42}'
    (found,) = cargo.cargo_records(line, records=cargo_known(line))
    assert isinstance(found, Malformed)
    assert "manifest_path" in found.message


def test_a_member_without_a_manifest_path_is_refused() -> None:
    incomplete = IncompleteMetadata(package="lost", needs="a manifest path")
    assert checked_workspace(
        read_metadata('{"packages":[{"name":"lost"}]}')
    ) == Err(error=incomplete)
    assert incomplete.message == "Cargo metadata for lost needs a manifest path"


def test_a_library_target_without_a_source_path_is_refused() -> None:
    package = CargoPackage(
        name="lost",
        manifest="/work/Cargo.toml",
        targets=FrozenList((
            Target(name="lost", source=None, kinds=FrozenList(("lib",))),
        )),
        dependency_paths=FrozenList(),
        shell=False,
        layer_problem=None,
    )
    assert library_of(package, root="/work") == Err(
        error=IncompleteMetadata(package="lost", needs="a target source path")
    )


@pytest.mark.parametrize(
    ("publish", "publishable"),
    FrozenList(((None, True), ((), False), (("crates-io",), True))),
)
def test_a_package_is_publishable_unless_its_registries_are_empty(
    publish: Sequence[str] | None, *, publishable: bool
) -> None:
    package = package_of(PackagePayload(name="p", publish=publish))
    assert package.publishable is publishable
