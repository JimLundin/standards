from collections.abc import Mapping
from typing import Final, TypedDict
lazy from collections.abc import Sequence

from standards_runtime.results import Ok, Result

from checks.base.schema import JsonValue, Malformed, Recoverable, Schema, valid

MANIFEST: Final = "package.json"


class WorkspacePackages(TypedDict, total=False, extra_items=JsonValue):
    packages: Sequence[str]


class PackageStandards(TypedDict, total=False, extra_items=JsonValue):
    layer: JsonValue


class PackageManifest(TypedDict, total=False, extra_items=JsonValue):
    name: Recoverable[str]
    standards: Recoverable[PackageStandards]
    version: str
    workspaces: Sequence[str] | WorkspacePackages
    imports: Recoverable[Mapping[str, JsonValue]]
    dependencies: Recoverable[Mapping[str, JsonValue]]
    devDependencies: Recoverable[Mapping[str, JsonValue]]


type Manifests = Mapping[str, PackageManifest | Malformed]

PACKAGE_MANIFEST: Final[Schema[PackageManifest]] = Schema(
    name="PackageManifest"
)


def load_package_json(
    document: PackageManifest | Malformed | None, *, path: str = MANIFEST
) -> Result[PackageManifest, Malformed]:
    if document is None:
        return Ok(value=PackageManifest())
    return valid(document, origin=path)
