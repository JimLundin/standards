from typing import Final
lazy from collections.abc import Mapping, Sequence

from checks.base.schema import JsonValue, Malformed
from checks.base.sides import language_of, side_of
from checks.plan import units
from ordered.types import FrozenList, FrozenOrderedSet
lazy from checks.base.git_index import File

REGULAR: Final = FrozenOrderedSet(("100644", "100755"))
COMPILER: Final = "tsconfig.json"
REDIRECTED_RESOLUTION: Final = FrozenOrderedSet((
    "baseUrl",
    "paths",
    "plugins",
    "rootDirs",
    "typeRoots",
))


def closed_resolution(compiler: JsonValue) -> bool:
    return (
        isinstance(compiler, dict)
        and compiler.get("noResolve") is True
        and compiler.get("types") == []
        and compiler.get("module") == "esnext"
        and compiler.get("libReplacement") is False
        and not any(name in compiler for name in REDIRECTED_RESOLUTION)
    )


def standalone_config(
    config: Mapping[str, JsonValue] | Malformed | None, files: Sequence[File]
) -> bool:
    if config is None or isinstance(config, Malformed):
        return False
    configured = config.get("files")
    listed = FrozenOrderedSet(file.path for file in files)
    return (
        "extends" not in config
        and "references" not in config
        and config.get("include", []) == []
        and isinstance(configured, list)
        and bool(configured)
        and all(isinstance(path, str) and path in listed for path in configured)
        and closed_resolution(config.get("compilerOptions"))
    )


def standalone(
    listing: Sequence[File], config: Mapping[str, JsonValue] | Malformed | None
) -> bool:
    return (
        standalone_config(config, listing)
        and any(file.path == COMPILER for file in listing)
        and not any(
            file.mode not in REGULAR or "node_modules" in file.path.split("/")
            for file in listing
        )
    )


def source_candidate_inputs(files: Sequence[File]) -> str:
    return units.digest(
        FrozenList(
            file.mode + " " + file.path
            if language_of(file.path) == "typescript"
            and side_of(file.path) == "tests"
            else file.blob + " " + file.path
            for file in files
        )
    )


def source_candidate(
    listing: Sequence[File], config: Mapping[str, JsonValue] | Malformed | None
) -> str | None:
    if not standalone(listing, config):
        return None
    return source_candidate_inputs(listing)
