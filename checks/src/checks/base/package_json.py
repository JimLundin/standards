from collections.abc import Mapping
from typing import TypedDict
lazy from collections.abc import Sequence

from checks.base.schema import JsonValue, Malformed, Recoverable, Schema, valid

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
    dependencies: Recoverable[Mapping[str, JsonValue]]
    devDependencies: Recoverable[Mapping[str, JsonValue]]
    peerDependencies: Recoverable[Mapping[str, JsonValue]]


type Manifests = Mapping[str, PackageManifest | Malformed]

PACKAGE_MANIFEST: Schema[PackageManifest] = Schema("PackageManifest")


def load_package_json(
    document: PackageManifest | Malformed | None, *, path: str = MANIFEST
) -> PackageManifest:
    if document is None:
        return {}
    return valid(document, path)
