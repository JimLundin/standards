from typing import Final, final
lazy from collections.abc import Mapping, Sequence

from checks.base.imports import Module, edges_of, parsings, source
from checks.base.values import reach
from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
    OrderedSet,
)
from standards_runtime.records import record
lazy from checks.base.imports import Parsed

CONFTEST: Final = "conftest.py"


@final
@record
class Located:
    folder: str
    path: str
    text: str | None


def conftest(path: str) -> bool:
    return path == CONFTEST or path.endswith(f"/{CONFTEST}")


def within(folder: str, *, path: str) -> str:
    return path.removeprefix(f"{folder}/")


def located(root: str, *, found: Sequence[Located]) -> FrozenList[Module]:
    return FrozenList(
        Module(
            path=f"{root}/{item.path}",
            origin=source(within(item.folder, path=item.path)),
            text=item.text,
        )
        for item in found
        if item.text is not None
    )


def unbounded(
    closure: OrderedSet[str],
    *,
    tests: OrderedSet[str],
    found: Mapping[str, Parsed | None],
) -> bool:
    return any(
        (parsing := found.get(path)) is None or parsing.dynamic
        for path in closure
        if path in tests
    )


def reached(
    modules: Sequence[Module], *, sources: Sequence[str], tests: Sequence[str]
) -> FrozenOrderedDict[str, FrozenList[str]]:
    found = parsings(modules)
    edges = edges_of(modules, found=found)
    testing = FrozenOrderedSet(tests)
    shared = FrozenOrderedSet(path for path in tests if conftest(path))
    closures = FrozenOrderedDict(
        (start, reach(FrozenOrderedSet((start,)) | shared, edges=edges))
        for start in tests
        if not conftest(start)
    ) | FrozenOrderedDict(
        (start, reach(FrozenOrderedSet((start,)), edges=edges))
        for start in sources
    )
    return FrozenOrderedDict(
        (start, FrozenList(path for path in sources if path in closure))
        for start, closure in closures.items()
        if not unbounded(closure, tests=testing, found=found)
    )
