from typing import TypedDict
lazy from collections.abc import Sequence

from checks.core.values import (
    Document,
    Inputs,
    InvalidInputError,
    Malformed,
    Schema,
    recorded,
)
lazy from checks.core.schema import JsonValue, Recoverable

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


PACKAGE_MANIFEST: Schema[PackageManifest] = Schema("PackageManifest")


def manifest_document(path: str) -> Document:
    return Document(path, PACKAGE_MANIFEST)


def load_package_json(
    document: PackageManifest | Malformed | None, *, path: str = MANIFEST
) -> PackageManifest:
    if document is None:
        return {}
    if isinstance(document, Malformed):
        raise InvalidInputError(document.message, path)
    return document


def manifest_at(inputs: Inputs, path: str) -> PackageManifest:
    return load_package_json(
        recorded(inputs, PACKAGE_MANIFEST, path), path=path
    )
