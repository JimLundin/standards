from pathlib import PurePosixPath
from typing import Final, final
lazy from collections.abc import Mapping, Sequence

from checks.base.package_json import PackageManifest, load_package_json
from checks.base.schema import EMPTY_MAPPING, Malformed
from checks.base.values import normalized, reach
from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
from standards_runtime.records import record
from standards_runtime.results import Err, Ok, Result, collected
lazy from checks.base.package_json import Manifests
lazy from checks.base.schema import JsonValue

from standards_typescript.rules.policy import (
    SyntaxNode,
    named_children,
    typescript_syntax,
)
from standards_typescript.rules.typescript_layers import (
    folders,
    manifest,
    nearest,
    specifiers,
)

TWINS: Final = FrozenOrderedDict({
    ".js": ".ts",
    ".jsx": ".tsx",
    ".mjs": ".mts",
    ".cjs": ".cts",
})


@final
@record
class Project:
    scripts: FrozenOrderedSet[str]
    manifests: FrozenOrderedDict[str, PackageManifest]
    packages: FrozenOrderedDict[str, str]


def folder_of(path: str) -> str:
    parent, *_ = folders(path)
    return parent


def project_of(
    scripts: Sequence[str], *, manifests: Manifests
) -> Result[Project, Malformed]:
    loaded = collected(
        Ok(value=(path, found.value))
        if isinstance(found := load_package_json(document, path=path), Ok)
        else found
        for path, document in manifests.items()
    )
    if isinstance(loaded, Err):
        return loaded
    declared = FrozenOrderedDict(loaded.value)
    return Ok(
        value=Project(
            scripts=FrozenOrderedSet(scripts),
            manifests=declared,
            packages=FrozenOrderedDict(
                (name, folder_of(path))
                for path, manifest in declared.items()
                if (name := manifest.get("name"))
            ),
        )
    )


def present(project: Project, *, target: str) -> FrozenList[str]:
    file = PurePosixPath(normalized(target))
    twin = TWINS.get(file.suffix)
    swapped = (str(file.with_suffix(twin)),) if twin is not None else ()
    return FrozenList(
        path
        for path in (str(file), *swapped, f"{file}.ts", f"{file}/index.ts")
        if path in project.scripts
    )


def wildcard(key: str, *, specifier: str) -> str | None:
    prefix, star, suffix = key.partition("*")
    fits = (
        specifier.startswith(prefix)
        and specifier.endswith(suffix)
        and len(specifier) >= len(prefix) + len(suffix)
    )
    if not fits or not (star or specifier == key):
        return None
    return specifier[len(prefix) : len(specifier) - len(suffix)]


def subpath(imports: Mapping[str, JsonValue], *, specifier: str) -> str | None:
    return next(
        (
            value.replace("*", inner)
            for key, value in imports.items()
            if isinstance(value, str)
            and (inner := wildcard(key, specifier=specifier)) is not None
        ),
        None,
    )


def package_name(specifier: str) -> str:
    parts = specifier.split("/")
    return "/".join(parts[:2] if specifier.startswith("@") else parts[:1])


def mapped(
    project: Project, *, folder: str, specifier: str
) -> FrozenList[str] | None:
    path = manifest(folder)
    declared = project.manifests.get(path, PackageManifest())
    found = subpath(
        declared.get("imports") or EMPTY_MAPPING, specifier=specifier
    )
    return (
        present(project, target=str(PurePosixPath(folder, found)))
        if found is not None
        else None
    )


def targets(
    project: Project, *, file: str, specifier: str
) -> FrozenList[str] | None:
    if specifier.startswith(("./", "../")):
        return present(
            project, target=f"{PurePosixPath(file).parent}/{specifier}"
        )
    if specifier.startswith("#"):
        return mapped(
            project,
            folder=nearest(file, manifests=project.manifests),
            specifier=specifier,
        )
    owner = project.packages.get(package_name(specifier))
    return FrozenList(
        path
        for path in project.scripts
        if owner is not None
        and nearest(path, manifests=project.manifests) == owner
    )


def dynamic(syntax: SyntaxNode) -> bool:
    return any(
        node.type == "call_expression"
        and (called := node.child_by_field_name("function")) is not None
        and called.type == "import"
        for node in named_children(syntax)
    )


def reached(
    texts: Mapping[str, str],
    *,
    manifests: Manifests,
    sources: Sequence[str],
    tests: Sequence[str],
) -> Result[FrozenOrderedDict[str, FrozenList[str]], Malformed]:
    found = project_of(FrozenList(texts), manifests=manifests)
    if isinstance(found, Err):
        return found
    project = found.value
    syntaxes = FrozenOrderedDict(
        (path, typescript_syntax(path, text=text))
        for path, text in texts.items()
    )
    resolved = FrozenList(
        (
            path,
            syntax,
            FrozenList(
                targets(project, file=path, specifier=specifier)
                for specifier in specifiers(syntax)
            ),
        )
        for path, syntax in syntaxes.items()
    )
    edges = FrozenOrderedDict(
        (
            path,
            FrozenList(t for found in each if found is not None for t in found),
        )
        for path, _, each in resolved
    )
    testing = FrozenOrderedSet(tests)
    unbounded = FrozenOrderedSet(
        path
        for path, syntax, each in resolved
        if path in testing and (None in each or dynamic(syntax))
    )
    closures = FrozenOrderedDict(
        (start, reach(FrozenOrderedSet((start,)), edges=edges))
        for start in (*tests, *sources)
    )
    return Ok(
        value=FrozenOrderedDict(
            (start, FrozenList(path for path in sources if path in closure))
            for start, closure in closures.items()
            if not closure & unbounded
        )
    )
