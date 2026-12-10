from pathlib import Path
lazy from collections.abc import Mapping

from checks.base.schema import Malformed
from checks.runtime.decoder import decode_toml
from standards_runtime.collections import FrozenList, FrozenOrderedSet
from standards_runtime.results import Err, Ok, Result, collected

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
    match decode_toml(path.read_text(encoding="utf-8"), schema=CargoManifest):
        case Err(error=error):
            return Err(error=error.at(str(path)))
        case found:
            return found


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
    return collected(
        member_at(path.parent)
        for pattern in member_patterns(manifest)
        for path in sorted(root.glob(f"{pattern}/{MANIFEST}"))
    )


def payload(
    root: Path, *, target: str | None
) -> Result[MetadataPayload, Malformed]:
    manifest = manifest_at(root)
    if isinstance(manifest, Err):
        return manifest
    found = members(root, manifest=manifest.value)
    if isinstance(found, Err):
        return found
    match metadata(
        root.as_posix(),
        manifest=manifest.value,
        members=found.value,
        target=target,
    ):
        case Err(error=error):
            return Err(error=Malformed(message=error.message))
        case assembled:
            return assembled


def described(
    project: str, *, environment: Mapping[str, str]
) -> Result[MetadataPayload, Malformed] | None:
    root = Path(project).absolute()
    target = environment.get("CARGO_TARGET_DIR")
    try:
        return payload(root, target=target)
    except FileNotFoundError:
        return None
    except OSError as error:
        return Err(error=Malformed(message=str(error)))
