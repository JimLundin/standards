import ast
from ast import AST, Constant, Import, ImportFrom, Name, parse, stmt, walk
from functools import cache
from pathlib import PurePosixPath
from typing import Final, final
lazy from collections.abc import Iterator, Mapping, Sequence

from std.collections import FrozenList, FrozenOrderedDict, FrozenOrderedSet
from std.record import record

from checks.base.modules import ModuleName, module_name
from checks.base.values import posix

DYNAMIC_ROOTS: Final = FrozenOrderedSet(
    FrozenList((name,)) for name in ("importlib", "runpy", "subprocess")
)
DUNDER_IMPORT: Final = "__import__"
MODULE_FLAG: Final = "-m"
MODULE_SUFFIXES: Final = FrozenOrderedSet((".py", ".pyw"))


@final
@record
class Source:
    module: ModuleName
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
    names: FrozenList[ModuleName]
    dynamic: bool


@final
@record
class Scan:
    imports: FrozenList[Import | ImportFrom]
    launches: bool


def importable(path: str) -> bool:
    return PurePosixPath(path).suffix in MODULE_SUFFIXES


def source(path: str) -> Source:
    file = PurePosixPath(posix(path)).with_suffix("")
    package = file.name == "__init__"
    match parts := (file.parent if package else file).parts:
        case ("src", *inside):
            module = FrozenList(inside)
        case _:
            module = FrozenList(parts)
    return Source(module=ModuleName(parts=module), package=package)


def resolve(node: ImportFrom, *, origin: Source) -> ModuleName:
    named = module_name(node.module or "")
    if node.level == 0:
        return named
    return origin.module.parent(
        node.level - 1 if origin.package else node.level
    ).child(named)


@final
@record
class ImportStatement:
    statement: stmt
    module: ModuleName
    members: FrozenList[ModuleName]


def statements(
    nodes: Sequence[AST], *, origin: Source
) -> Iterator[ImportStatement]:
    for node in nodes:
        match node:
            case Import():
                yield from (
                    ImportStatement(
                        statement=node,
                        module=module_name(alias.name),
                        members=FrozenList(),
                    )
                    for alias in node.names
                )
            case ImportFrom():
                module = resolve(node, origin=origin)
                members = FrozenList(
                    module.child(module_name(alias.name))
                    for alias in node.names
                )
                yield ImportStatement(
                    statement=node, module=module, members=members
                )
            case _:
                pass


def imported(tree: ast.Module, *, origin: Source) -> Iterator[ImportStatement]:
    return statements(FrozenList(walk(tree)), origin=origin)


def named(nodes: Sequence[AST], *, origin: Source) -> Iterator[ModuleName]:
    for found in statements(nodes, origin=origin):
        yield from found.module.enclosing()
        yield from found.members


def launches(node: AST) -> bool:
    return (isinstance(node, Name) and node.id == DUNDER_IMPORT) or (
        isinstance(node, Constant) and node.value == MODULE_FLAG
    )


def importing(nodes: Sequence[AST], *, origin: Source) -> bool:
    return any(
        found.module.parts[:1] in DYNAMIC_ROOTS
        for found in statements(nodes, origin=origin)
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


def paths_of(modules: Sequence[Module]) -> FrozenOrderedDict[ModuleName, str]:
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
