import ast
from dataclasses import dataclass
from functools import cache
from pathlib import PurePosixPath
from typing import Final, final
lazy from collections.abc import Iterator, Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.base.sides import language_of
from checks.base.values import posix

DYNAMIC: Final = FrozenOrderedSet(("importlib", "runpy", "subprocess"))
DUNDER_IMPORT: Final = "__import__"
MODULE_FLAG: Final = "-m"


@final
@dataclass(frozen=True, slots=True)
class Source:
    module: str
    package: bool = False


@final
@dataclass(frozen=True, slots=True)
class Module:
    path: str
    origin: Source
    text: str


@final
@dataclass(frozen=True, slots=True)
class Parsed:
    names: FrozenList[str]
    dynamic: bool


@final
@dataclass(frozen=True, slots=True)
class Scan:
    imports: FrozenList[ast.Import | ast.ImportFrom]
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
    return Source(module, package=package)


def parent(module: str, levels: int) -> str:
    enclosing, _, _ = module.rpartition(".")
    return parent(enclosing, levels - 1) if levels else module


def resolve(node: ast.ImportFrom, origin: Source) -> str:
    if node.level == 0:
        return str(node.module)
    base = parent(
        origin.module, node.level - 1 if origin.package else node.level
    )
    return ".".join(part for part in (base, node.module) if part)


def statements(
    nodes: Sequence[ast.AST], origin: Source
) -> Iterator[tuple[ast.stmt, str, FrozenList[str]]]:
    for node in nodes:
        match node:
            case ast.Import():
                yield from (
                    (node, alias.name, FrozenList()) for alias in node.names
                )
            case ast.ImportFrom():
                module = resolve(node, origin)
                members = FrozenList(
                    f"{module}.{alias.name}" for alias in node.names
                )
                yield node, module, members
            case _:
                pass


def imported(
    tree: ast.Module, origin: Source
) -> Iterator[tuple[ast.stmt, str, FrozenList[str]]]:
    return statements(FrozenList(ast.walk(tree)), origin)


def enclosing(name: str) -> Iterator[str]:
    parts = name.split(".")
    yield from (".".join(parts[:end]) for end in range(len(parts), 0, -1))


def named(nodes: Sequence[ast.AST], origin: Source) -> Iterator[str]:
    for _, module, members in statements(nodes, origin):
        yield from enclosing(module)
        yield from members


def launches(node: ast.AST) -> bool:
    return (isinstance(node, ast.Name) and node.id == DUNDER_IMPORT) or (
        isinstance(node, ast.Constant) and node.value == MODULE_FLAG
    )


def importing(nodes: Sequence[ast.AST], origin: Source) -> bool:
    return any(
        top in DYNAMIC
        for _, module, _ in statements(nodes, origin)
        for top, _, _ in (module.partition("."),)
    )


@cache
def scanned(text: str) -> Scan | None:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    nodes = FrozenList(ast.walk(tree))
    return Scan(
        FrozenList(
            node
            for node in nodes
            if isinstance(node, ast.Import | ast.ImportFrom)
        ),
        any(launches(node) for node in nodes),
    )


@cache
def parsed(module: Module) -> Parsed | None:
    match scanned(module.text):
        case Scan() as found:
            return Parsed(
                FrozenList(
                    FrozenOrderedSet(named(found.imports, module.origin))
                ),
                found.launches or importing(found.imports, module.origin),
            )
        case None:
            return None


def paths_of(modules: Sequence[Module]) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(
        (module.origin.module, module.path) for module in reversed(modules)
    )


def edges_of(
    modules: Sequence[Module], found: Mapping[str, Parsed | None]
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
