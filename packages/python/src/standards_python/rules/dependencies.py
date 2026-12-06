import re
from typing import TYPE_CHECKING, Literal

from ordered.types import FrozenList, FrozenOrderedDict

from standards_python.rules.pyproject import Pyproject, UvSource, load_pyproject

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

    from checks.base.schema import Malformed

type Use = Literal["runtime", "dev"]

DISTRIBUTION = re.compile(r"[-_.]+")
REQUIREMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def distribution(name: str) -> str:
    return DISTRIBUTION.sub("-", name).lower()


def requirement(text: str) -> str:
    found = REQUIREMENT.match(text)
    return distribution(found.group()) if found else ""


def entries(declared: UvSource | Sequence[UvSource]) -> Sequence[UvSource]:
    return (declared,) if isinstance(declared, UvSource) else declared


def sourced(
    pyproject: Pyproject | Malformed | None,
) -> Iterator[tuple[str, UvSource]]:
    for name, declared in load_pyproject(pyproject).tool.uv.sources.items():
        for entry in entries(declared):
            yield distribution(name), entry


def dependency_roots(
    pyproject: Pyproject | Malformed | None, members: Mapping[str, str]
) -> FrozenList[str]:
    named = FrozenOrderedDict(
        (distribution(name), path) for name, path in members.items()
    )
    return FrozenList(
        root
        for name, entry in sourced(pyproject)
        for root in source_root(entry, named.get(name))
    )


def workspace_sourced(pyproject: Pyproject | Malformed | None) -> bool:
    return any(entry.workspace for _, entry in sourced(pyproject))


def source_root(entry: UvSource, member: str | None) -> Iterator[str]:
    if entry.path:
        yield entry.path
    elif entry.workspace and member is not None:
        yield member


def path_sources(
    pyproject: Pyproject | Malformed | None,
) -> FrozenList[tuple[str, str]]:
    return FrozenList(
        (name, entry.path) for name, entry in sourced(pyproject) if entry.path
    )


def workspace_names(pyproject: Pyproject | Malformed | None) -> FrozenList[str]:
    return FrozenList(
        name for name, entry in sourced(pyproject) if entry.workspace
    )


def use_of(dependent: Pyproject | Malformed | None, name: str) -> Use | None:
    wanted = distribution(name)
    loaded = load_pyproject(dependent)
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


def entry_points(
    pyproject: Pyproject | Malformed | None,
) -> FrozenList[tuple[str, str]]:
    return FrozenList(
        (module, attribute)
        for group in load_pyproject(pyproject).project.entry_points.values()
        for target in group.values()
        for module, attribute in (attribute_of(target),)
        if attribute
    )
