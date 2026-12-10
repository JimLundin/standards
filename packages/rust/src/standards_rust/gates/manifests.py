from pathlib import Path
lazy from collections.abc import Mapping

from checks.base.schema import Malformed, valid
from checks.runtime.decoder import decode_toml
from standards_runtime.collections import FrozenList, FrozenOrderedSet
from standards_runtime.results import Err, Ok, Result, collected, mapped

from standards_rust.rules.manifests import (
    LAYOUT,
    MANIFEST,
    Member,
    member_patterns,
    metadata,
)
from standards_rust.rules.rust_config import CargoManifest
lazy from standards_rust.rules.cargo import MetadataPayload


def manifest_at(folder: Path) -> Result[CargoManifest, Malformed]:
    path = folder / MANIFEST
    return valid(
        decode_toml(path.read_text(encoding="utf-8"), schema=CargoManifest),
        origin=str(path),
    )


def member_at(folder: Path) -> Result[Member, Malformed]:
    manifest = manifest_at(folder)
    if isinstance(manifest, Err):
        return manifest
    files = (
        found.relative_to(folder).as_posix()
        for glob in LAYOUT
        for found in folder.glob(glob)
    )
    return Ok(
        value=Member(
            folder=folder.as_posix(),
            manifest=manifest.value,
            files=FrozenOrderedSet(sorted(files)),
        )
    )


def members(
    root: Path, *, manifest: CargoManifest
) -> Result[FrozenList[Member], Malformed]:
    found = collected(
        member_at(path.parent)
        for pattern in member_patterns(manifest)
        for path in sorted(root.glob(f"{pattern}/{MANIFEST}"))
    )
    return mapped(found, change=FrozenList)


def payload(root: Path, *, target: str | None) -> MetadataPayload | Malformed:
    manifest = manifest_at(root)
    if isinstance(manifest, Err):
        return manifest.error
    found = members(root, manifest=manifest.value)
    if isinstance(found, Err):
        return found.error
    assembled = metadata(
        root.as_posix(),
        manifest=manifest.value,
        members=found.value,
        target=target,
    )
    if isinstance(assembled, Err):
        return Malformed(message=assembled.error.message)
    return assembled.value


def described(
    project: str, *, environment: Mapping[str, str]
) -> MetadataPayload | Malformed | None:
    root = Path(project).absolute()
    target = environment.get("CARGO_TARGET_DIR")
    try:
        return payload(root, target=target)
    except FileNotFoundError:
        return None
    except OSError as error:
        return Malformed(message=str(error))
