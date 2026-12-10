from pathlib import Path
from typing import assert_never
lazy from collections.abc import Mapping

from checks.base.schema import InvalidInputError, Malformed, valid
from checks.runtime.decoder import decode_toml
from standards_runtime.collections import FrozenList, FrozenOrderedSet
from standards_runtime.results import Err, Ok

from standards_rust.rules.manifests import (
    LAYOUT,
    MANIFEST,
    Member,
    member_patterns,
    metadata,
)
from standards_rust.rules.rust_config import CargoManifest
lazy from standards_rust.rules.cargo import MetadataPayload


def manifest_at(folder: Path) -> CargoManifest:
    path = folder / MANIFEST
    return valid(
        decode_toml(path.read_text(encoding="utf-8"), schema=CargoManifest),
        origin=str(path),
    )


def member_at(folder: Path) -> Member:
    files = (
        found.relative_to(folder).as_posix()
        for glob in LAYOUT
        for found in folder.glob(glob)
    )
    return Member(
        folder=folder.as_posix(),
        manifest=manifest_at(folder),
        files=FrozenOrderedSet(sorted(files)),
    )


def members(root: Path, *, manifest: CargoManifest) -> FrozenList[Member]:
    return FrozenList(
        member_at(found.parent)
        for pattern in member_patterns(manifest)
        for found in sorted(root.glob(f"{pattern}/{MANIFEST}"))
    )


def described(
    project: str, *, environment: Mapping[str, str]
) -> MetadataPayload | Malformed | None:
    root = Path(project).absolute()
    target = environment.get("CARGO_TARGET_DIR")
    try:
        manifest = manifest_at(root)
        found = metadata(
            root.as_posix(),
            manifest=manifest,
            members=members(root, manifest=manifest),
            target=target,
        )
    except FileNotFoundError:
        return None
    except (InvalidInputError, OSError) as error:
        return Malformed(message=str(error))
    match found:
        case Ok(value=payload):
            return payload
        case Err(error=nameless):
            return Malformed(message=nameless.message)
        case _:
            assert_never(found)
