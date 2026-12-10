import re
from pathlib import PurePosixPath
from typing import Final, Literal
lazy from collections.abc import Iterator, Mapping, Sequence

from checks.base.imports import source
from checks.base.values import normalized, posix
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.results import Err, Result
lazy from checks.base.git_index import Entry, Snapshot
lazy from checks.base.schema import Malformed
lazy from checks.base.sides import Side

from standards_python.rules.catalog import PYTHON_CODE
from standards_python.rules.pyproject import Pyproject, UvSource, load_pyproject

type Use = Literal["runtime", "dev"]

MANIFEST: Final = "pyproject.toml"

DISTRIBUTION: Final = re.compile(r"[-_.]+")
REQUIREMENT: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def distribution(name: str) -> str:
    return DISTRIBUTION.sub("-", name).lower()


def requirement(text: str) -> str:
    found = REQUIREMENT.match(text)
    return distribution(found.group()) if found else ""


def entries(declared: UvSource | Sequence[UvSource]) -> Sequence[UvSource]:
    return (declared,) if isinstance(declared, UvSource) else declared


def sourced(pyproject: Pyproject) -> Iterator[tuple[str, UvSource]]:
    for name, declared in pyproject.tool.uv.sources.items():
        for entry in entries(declared):
            yield distribution(name), entry


def dependency_roots(
    pyproject: Pyproject, *, members: Mapping[str, str]
) -> FrozenList[str]:
    named = FrozenOrderedDict(
        (distribution(name), path) for name, path in members.items()
    )
    return FrozenList(
        root
        for name, entry in sourced(pyproject)
        for root in source_root(entry, member=named.get(name))
    )


def workspace_sourced(pyproject: Pyproject) -> bool:
    return any(entry.workspace for _, entry in sourced(pyproject))


def source_root(entry: UvSource, *, member: str | None) -> Iterator[str]:
    if entry.path:
        yield entry.path
    elif entry.workspace and member is not None:
        yield member


def path_sources(pyproject: Pyproject) -> FrozenList[tuple[str, str]]:
    return FrozenList(
        (name, entry.path) for name, entry in sourced(pyproject) if entry.path
    )


def workspace_names(pyproject: Pyproject) -> FrozenList[str]:
    return FrozenList(
        name for name, entry in sourced(pyproject) if entry.workspace
    )


def use_of(loaded: Pyproject, *, name: str) -> Use | None:
    wanted = distribution(name)
    if wanted in map(requirement, loaded.project.dependencies):
        return "runtime"
    grouped = FrozenList(
        requirement(declared)
        for group in loaded.dependency_groups.values()
        for declared in group
        if isinstance(declared, str)
    )
    return "dev" if wanted in grouped else None


def attribute_of(target: str) -> tuple[str, str]:
    module, _, attribute = target.partition(":")
    head, _, _ = attribute.partition(".")
    return module, head


def entry_points(pyproject: Pyproject) -> FrozenList[tuple[str, str]]:
    return FrozenList(
        (module, attribute)
        for group in pyproject.project.entry_points.values()
        for module, attribute in map(attribute_of, group.values())
        if attribute
    )


def entry_loaded(
    declared: Pyproject, *, paths: Sequence[str]
) -> FrozenList[tuple[str, str]]:
    found = entry_points(declared)
    return FrozenList(
        (posix(path), attribute)
        for path in paths
        for module, attribute in found
        if source(posix(path)).module == module
    )


def folder_of(taken: Snapshot) -> str:
    return taken.prefix.rstrip("/") or "."


def inside(folder: str, *, path: str) -> str | None:
    if folder == ".":
        return path
    prefix = f"{folder}/"
    return path.removeprefix(prefix) if path.startswith(prefix) else None


def python_on(path: str | None, *, side: Side) -> bool:
    return path is not None and PYTHON_CODE.side(path) == side


def python_entries(
    taken: Snapshot, *, folder: str, side: Side
) -> FrozenList[Entry]:
    return FrozenList(
        entry
        for entry in taken.worktree
        if python_on(inside(folder, path=entry.path), side=side)
    )


def manifest_folders(taken: Snapshot, *, folder: str) -> FrozenList[str]:
    found = FrozenList(
        str(PurePosixPath(entry.path).parent)
        for entry in taken.worktree
        if PurePosixPath(entry.path).name == MANIFEST
    )
    return FrozenList(other for other in found if other != folder)


def reaches(
    declared: Pyproject, *, dependent: str, folder: str, name: str
) -> bool:
    wanted = distribution(name)
    return wanted in workspace_names(declared) or any(
        found == wanted and normalized(f"{dependent}/{path}") == folder
        for found, path in path_sources(declared)
    )


def dependent_use(
    declared: Result[Pyproject, Malformed] | None,
    *,
    dependent: str,
    folder: str,
    name: str,
) -> Use | None:
    loaded = load_pyproject(declared)
    if isinstance(loaded, Err) or not reaches(
        loaded.value, dependent=dependent, folder=folder, name=name
    ):
        return None
    return use_of(loaded.value, name=name)


def called_side(use: Use) -> Side:
    return "sources" if use == "runtime" else "tests"


def own_callers(taken: Snapshot, *, side: Side) -> FrozenList[Entry]:
    if side != "tests":
        return FrozenList()
    return python_entries(taken, folder=folder_of(taken), side="sources")
