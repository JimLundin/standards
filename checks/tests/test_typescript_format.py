import json
lazy from collections.abc import Mapping

import pytest

from checks.base.git_index import File
from checks.base.package_json import PackageManifest
from checks.base.schema import JsonValue, Malformed
from checks.rules.typescript.typescript_format import (
    member_manifests,
    owner,
    pattern_supported,
    scopes,
)
from tests.helpers import manifests

MEMBERS = ("packages/a/package.json", "packages/b/package.json")
PATHS = (
    "package.json",
    *MEMBERS,
    "apps/x/package.json",
    "packages/a/src/package.json.ts",
    "packages/c/notpackage.json",
    "README.md",
)


def tracked(*paths: str, mode: str = "100644") -> tuple[File, ...]:
    return tuple(File(path, f"{mode} sha") for path in paths)


FILES = tracked(*PATHS)


def workspaces(declared: JsonValue) -> PackageManifest:
    return {"workspaces": json.loads(json.dumps(declared))}


@pytest.mark.parametrize(
    "declared",
    [
        ["./packages/*/", "tools"],
        ["packages/a", "packages/b"],
        {"packages": ["packages/*"]},
    ],
)
def test_the_members_are_the_manifests_the_workspaces_match(
    declared: JsonValue,
) -> None:
    assert member_manifests(FILES, workspaces(declared)) == MEMBERS


@pytest.mark.parametrize(
    "files",
    [
        FILES[1:],
        (*FILES, *tracked("packages/a/link", mode="120000")),
        (*FILES, *tracked(".oxfmtrc.json")),
        (*FILES, *tracked(".oxfmtrc.jsonc")),
        (*FILES, *tracked("src/[id].ts")),
        (*FILES, *tracked("src/a?.ts")),
        (*FILES, *tracked("-rf.ts")),
        (*FILES, *tracked("!a.ts")),
        (*FILES, *tracked("src\\a.ts")),
    ],
)
def test_files_formatting_cannot_name_safely_leave_no_members(
    files: tuple[File, ...],
) -> None:
    assert member_manifests(files, workspaces(["packages/*"])) == ()


def test_an_executable_file_keeps_the_members() -> None:
    files = (*FILES, *tracked("bin/run.ts", mode="100755"))
    assert member_manifests(files, workspaces(["packages/*"])) == MEMBERS


@pytest.mark.parametrize(
    "manifest",
    [
        None,
        Malformed("bad"),
        {},
        workspaces([]),
        workspaces({"nohoist": ["packages/*"]}),
        workspaces(["packages/**"]),
        workspaces(["packages/*", "packages/a*"]),
        workspaces(["packages/*", "../shared"]),
        workspaces(["packages/*", "packages/./a"]),
        workspaces(["packages/*", "packages/{a,b}"]),
    ],
)
def test_workspaces_formatting_cannot_follow_leave_no_members(
    manifest: PackageManifest | Malformed | None,
) -> None:
    assert member_manifests(FILES, manifest) == ()


@pytest.mark.parametrize(
    ("pattern", "supported"),
    [
        ("packages/*", True),
        ("@scope/a-b_c.d", True),
        ("*", True),
        ("packages/.", False),
        ("../packages", False),
        ("packages/a*", False),
        ("packages/**", False),
        ("packages//a", False),
    ],
)
def test_a_pattern_is_supported_part_by_part(
    pattern: str, supported: bool
) -> None:
    assert pattern_supported(pattern) is supported


NAMED = {
    "package.json": json.dumps({"workspaces": ["packages/*"]}),
    "packages/a/package.json": '{"name": "a"}',
    "packages/b/package.json": '{"name": "b"}',
}


def test_each_uniquely_named_member_is_a_format_scope() -> None:
    assert scopes(FILES, manifests(NAMED)) == ("packages/a", "packages/b")


@pytest.mark.parametrize(
    "members",
    [
        {"packages/b/package.json": "{}"},
        {"packages/b/package.json": '{"name": ""}'},
        {"packages/b/package.json": '{"name": "a"}'},
        {"packages/b/package.json": "["},
    ],
)
def test_members_without_unique_names_leave_no_scopes(
    members: Mapping[str, str],
) -> None:
    assert scopes(FILES, manifests({**NAMED, **members})) == ()


def test_a_member_missing_its_manifest_leaves_no_scopes() -> None:
    texts = {key: value for key, value in NAMED.items() if "/b/" not in key}
    assert scopes(FILES, manifests(texts)) == ()


@pytest.mark.parametrize("member", [".config", "node_modules"])
def test_a_hidden_or_installed_member_leaves_no_scopes(member: str) -> None:
    path = f"{member}/package.json"
    texts = {
        "package.json": json.dumps({"workspaces": ["*"]}),
        path: '{"name": "hidden"}',
    }
    assert scopes(tracked("package.json", path), manifests(texts)) == ()


def test_a_path_is_owned_by_its_deepest_scope() -> None:
    found = ("packages", "packages/a", "packages/ab")
    assert owner("packages/a/src/x.ts", found) == "packages/a"
    assert owner("packages/ab/x.ts", found) == "packages/ab"
    assert owner("packages/x.ts", found) == "packages"
    assert owner("packages", found) == "."
    assert owner("apps/x.ts", found) == "."
