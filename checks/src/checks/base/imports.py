from ast import AST, Constant, Import, ImportFrom, Name, parse, stmt, walk
from ast import Module as ParsedModule
from functools import cache
from pathlib import PurePosixPath
from typing import Final, final
lazy from collections.abc import Iterator, Mapping, Sequence

from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
from standards_runtime.records import record

from checks.base.sides import language_of
from checks.base.values import posix

DYNAMIC: Final = FrozenOrderedSet(("importlib", "runpy", "subprocess"))
DUNDER_IMPORT: Final = "__import__"
MODULE_FLAG: Final = "-m"


@final
@record
class Source:
    module: str
    package: bool = False


@final
@record
class Module:
    path: str
    origin: Source
    text: str


@final
@record
class Parsed:
    names: FrozenList[str]
    dynamic: bool


@final
@record
class Scan:
    imports: FrozenList[Import | ImportFrom]
    launches: bool


def importable(path: str) -> bool:
    return language_of(path) == "python"


def source(path: str) -> Source:
    file = PurePosixPath(posix(path)).with_suffix("")
    package = file.name == "__init__"
    match parts := (file.parent if package else file).parts:
        case ("src", *inside):
            module = ".".join(inside)
        case _:
            module = ".".join(parts)
    return Source(module=module, package=package)


def parent(module: str, *, levels: int) -> str:
    enclosing, _, _ = module.rpartition(".")
    return parent(enclosing, levels=levels - 1) if levels else module


def resolve(node: ImportFrom, *, origin: Source) -> str:
    if node.level == 0:
        return str(node.module)
    base = parent(
        origin.module, levels=node.level - 1 if origin.package else node.level
    )
    return ".".join(part for part in (base, node.module) if part)


@final
@record
class ImportStatement:
    statement: stmt
    module: str
    members: FrozenList[str]


def statements(
    nodes: Sequence[AST], *, origin: Source
) -> Iterator[ImportStatement]:
    for node in nodes:
        match node:
            case Import():
                yield from (
                    ImportStatement(
                        statement=node, module=alias.name, members=FrozenList()
                    )
                    for alias in node.names
                )
            case ImportFrom():
                module = resolve(node, origin=origin)
                members = FrozenList(
                    f"{module}.{alias.name}" for alias in node.names
                )
                yield ImportStatement(
                    statement=node, module=module, members=members
                )
            case _:
                pass


def imported(
    tree: ParsedModule, *, origin: Source
) -> Iterator[ImportStatement]:
    return statements(FrozenList(walk(tree)), origin=origin)


def enclosing(name: str) -> Iterator[str]:
    parts = name.split(".")
    yield from (".".join(parts[:end]) for end in range(len(parts), 0, -1))


def named(nodes: Sequence[AST], *, origin: Source) -> Iterator[str]:
    for found in statements(nodes, origin=origin):
        yield from enclosing(found.module)
        yield from found.members


def launches(node: AST) -> bool:
    return (isinstance(node, Name) and node.id == DUNDER_IMPORT) or (
        isinstance(node, Constant) and node.value == MODULE_FLAG
    )


def importing(nodes: Sequence[AST], *, origin: Source) -> bool:
    return any(
        top in DYNAMIC
        for found in statements(nodes, origin=origin)
        for top, _, _ in (found.module.partition("."),)
    )


@cache
def scanned(text: str) -> Scan | None:
    try:
        tree = parse(text)
    except SyntaxError:
        return None
    nodes = FrozenList(walk(tree))
    return Scan(
        imports=FrozenList(
            node for node in nodes if isinstance(node, Import | ImportFrom)
        ),
        launches=any(launches(node) for node in nodes),
    )


@cache
def parsed(module: Module) -> Parsed | None:
    match scanned(module.text):
        case Scan() as found:
            return Parsed(
                names=FrozenList(
                    FrozenOrderedSet(named(found.imports, origin=module.origin))
                ),
                dynamic=found.launches
                or importing(found.imports, origin=module.origin),
            )
        case None:
            return None


def paths_of(modules: Sequence[Module]) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(
        (module.origin.module, module.path) for module in reversed(modules)
    )


def edges_of(
    modules: Sequence[Module], *, found: Mapping[str, Parsed | None]
) -> FrozenOrderedDict[str, FrozenList[str]]:
    paths = paths_of(modules)
    return FrozenOrderedDict(
        (
            path,
            FrozenList(
                target
                for name in parsing.names
                if (target := paths.get(name)) is not None
            ),
        )
        for path, parsing in found.items()
        if parsing is not None
    )


def parsings(
    modules: Sequence[Module],
) -> FrozenOrderedDict[str, Parsed | None]:
    return FrozenOrderedDict(
        (module.path, parsed(module)) for module in modules
    )
