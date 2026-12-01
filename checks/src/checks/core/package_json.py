from typing import TypedDict
lazy from collections.abc import Sequence

from checks.core.decoding import (
    DecodeError,
    JsonValue,
    Recoverable,
    decode_json,
)

MANIFEST = "package.json"


class WorkspacePackages(TypedDict, total=False):
    packages: Sequence[str]


class PackageStandards(TypedDict, total=False):
    layer: JsonValue
    library: Recoverable[bool]


class PackageManifest(TypedDict, total=False):
    name: Recoverable[str]
    standards: Recoverable[PackageStandards]
    version: str
    workspaces: Sequence[str] | WorkspacePackages


def load_package_json(
    source: str | None, *, path: str = MANIFEST
) -> PackageManifest:
    if source is None:
        return {}
    try:
        return decode_json(source, PackageManifest)
    except DecodeError as error:
        detail = f"{path}: {error}"
        raise DecodeError(detail) from None
