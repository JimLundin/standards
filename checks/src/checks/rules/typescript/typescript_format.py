import re
from pathlib import PurePosixPath
lazy from collections.abc import Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedSet

from checks.base.package_json import (
    MANIFEST,
    Manifests,
    PackageManifest,
    load_package_json,
)
from checks.base.schema import InvalidInputError, Malformed
from checks.base.values import matches, required
lazy from checks.base.git_index import File

LITERAL_OR_SINGLE_WILDCARD = re.compile(r"(?:[A-Za-z0-9_.@-]+|\*)$")
UNSAFE_ARGUMENT = re.compile(r"[*?\[\]{}\\]|^[-!]")
SCRIPTS = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
CONFIGS = (".oxfmtrc.json", ".oxfmtrc.jsonc")


def independently_formatted(path: str) -> bool:
    return path.endswith(SCRIPTS)


def pattern_supported(pattern: str) -> bool:
    return all(
        part not in {".", ".."} and LITERAL_OR_SINGLE_WILDCARD.fullmatch(part)
        for part in pattern.split("/")
    )


def member_manifests(
    files: Sequence[File], manifest: PackageManifest | Malformed | None
) -> FrozenList[str]:
    if any(
        file.mode not in {"100644", "100755"}
        or file.path in CONFIGS
        or UNSAFE_ARGUMENT.search(file.path)
        for file in files
    ):
        return FrozenList()
    if not any(file.path == MANIFEST for file in files):
        return FrozenList()
    try:
        declared = load_package_json(manifest).get("workspaces", ())
    except InvalidInputError:
        return FrozenList()
    if isinstance(declared, dict):
        declared = declared.get("packages", ())
    patterns = FrozenList(
        pattern.removeprefix("./").removesuffix("/") for pattern in declared
    )
    if not patterns or not all(map(pattern_supported, patterns)):
        return FrozenList()
    return FrozenList(
        file.path
        for file in files
        if file.path.endswith(f"/{MANIFEST}")
        and any(
            matches(str(PurePosixPath(file.path).parent), pattern)
            for pattern in patterns
        )
    )


def scopes(files: Sequence[File], manifests: Manifests) -> FrozenList[str]:
    candidates = member_manifests(files, manifests.get(MANIFEST))
    directories = FrozenList(PurePosixPath(path).parent for path in candidates)
    if any(
        part.startswith(".") or part == "node_modules"
        for directory in directories
        for part in directory.parts
    ):
        return FrozenList()
    try:
        names = FrozenList(
            load_package_json(manifests.get(path), path=path).get("name")
            for path in candidates
        )
    except InvalidInputError:
        return FrozenList()
    if not all(names) or len(FrozenOrderedSet(names)) != len(names):
        return FrozenList()
    return FrozenList(map(str, directories))


def owner(path: str, scopes: Sequence[str]) -> str:
    return max(
        (scope for scope in scopes if path.startswith(f"{scope}/")),
        key=len,
        default=".",
    )


def selected_paths(
    paths: Sequence[str], owners: Mapping[str, str], selected: Sequence[str]
) -> FrozenList[str]:
    wanted = FrozenOrderedSet(selected)
    return FrozenList(
        path
        for path in paths
        if not wanted or path not in owners or required(owners, path) in wanted
    )


def config_flags(configs: Sequence[str], standard: str) -> FrozenList[str]:
    return FrozenList(() if configs else (f"--config={standard}",))
