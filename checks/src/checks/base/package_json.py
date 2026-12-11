from collections.abc import Mapping
from typing import Final, TypedDict
lazy from collections.abc import Sequence

from std.result import Err, Ok, Result
from std.schema import JsonValue, Malformed

from checks.base.schema import Schema

MANIFEST: Final = "package.json"


class WorkspacePackages(TypedDict, total=False, extra_items=JsonValue):
    packages: Sequence[str]


class PackageStandards(TypedDict, total=False, extra_items=JsonValue):
    layer: JsonValue


class PackageManifest(TypedDict, total=False, extra_items=JsonValue):
    name: str | None
    standards: PackageStandards | None
    version: str
    workspaces: Sequence[str] | WorkspacePackages
    imports: Mapping[str, JsonValue] | None
    dependencies: Mapping[str, JsonValue] | None
    devDependencies: Mapping[str, JsonValue] | None


type Manifests = Mapping[str, Result[PackageManifest, Malformed]]

PACKAGE_MANIFEST: Final[Schema[PackageManifest]] = Schema(
    name="PackageManifest"
)


def load_package_json(
    document: Result[PackageManifest, Malformed] | None, *, path: str = MANIFEST
) -> Result[PackageManifest, Malformed]:
    match document:
        case None:
            return Ok(value=PackageManifest())
        case Err(error=error):
            return Err(error=error.at(path))
        case _:
            return document
