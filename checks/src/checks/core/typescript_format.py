import re
from pathlib import PurePosixPath
lazy from collections.abc import Sequence

from ordered.types import FrozenList, FrozenOrderedSet

from checks.core.package_json import MANIFEST, PACKAGE_MANIFEST, PackageManifest
from checks.core.values import Malformed, matches, recorded
lazy from checks.core.git_index import File
lazy from checks.core.values import Inputs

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
    if isinstance(manifest, Malformed):
        return FrozenList()
    declared = (manifest or PackageManifest()).get("workspaces", ())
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


def scopes(files: Sequence[File], inputs: Inputs) -> FrozenList[str]:
    candidates = member_manifests(
        files, recorded(inputs, PACKAGE_MANIFEST, MANIFEST)
    )
    directories = FrozenList(PurePosixPath(path).parent for path in candidates)
    if any(
        part.startswith(".") or part == "node_modules"
        for directory in directories
        for part in directory.parts
    ):
        return FrozenList()
    manifests = FrozenList(
        recorded(inputs, PACKAGE_MANIFEST, path) for path in candidates
    )
    names = FrozenList(
        manifest.get("name")
        for manifest in manifests
        if manifest is not None and not isinstance(manifest, Malformed)
    )
    if (
        len(names) != len(candidates)
        or not all(names)
        or len(FrozenOrderedSet(names)) != len(names)
    ):
        return FrozenList()
    return FrozenList(map(str, directories))


def owner(path: str, scopes: Sequence[str]) -> str:
    return max(
        (scope for scope in scopes if path.startswith(f"{scope}/")),
        key=len,
        default=".",
    )
