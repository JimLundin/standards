import ast
from dataclasses import dataclass
lazy from collections.abc import Iterator, Mapping, Sequence

from checks.base.values import reach
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from standards_python.rules.purity import imported
from standards_python.rules.python_source import source
lazy from standards_python.rules.python_source import Source

CONFTEST = "conftest.py"
DYNAMIC = FrozenOrderedSet(("importlib", "runpy", "subprocess"))
DUNDER_IMPORT = "__import__"
MODULE_FLAG = "-m"


@dataclass(frozen=True, slots=True)
class Module:
    path: str
    origin: Source
    text: str


@dataclass(frozen=True, slots=True)
class Located:
    folder: str
    path: str
    text: str | None


@dataclass(frozen=True, slots=True)
class Parsed:
    names: FrozenList[str]
    dynamic: bool


def enclosing(name: str) -> Iterator[str]:
    parts = name.split(".")
    yield from (".".join(parts[:end]) for end in range(len(parts), 0, -1))


def named(tree: ast.Module, origin: Source) -> Iterator[str]:
    for _, module, members in imported(tree, origin):
        yield from enclosing(module)
        yield from members


def launches(node: ast.AST) -> bool:
    return (isinstance(node, ast.Name) and node.id == DUNDER_IMPORT) or (
        isinstance(node, ast.Constant) and node.value == MODULE_FLAG
    )


def dynamic(tree: ast.Module, origin: Source) -> bool:
    return any(
        top in DYNAMIC
        for _, module, _ in imported(tree, origin)
        for top, _, _ in (module.partition("."),)
    ) or any(launches(node) for node in ast.walk(tree))


def parsed(module: Module) -> Parsed | None:
    try:
        tree = ast.parse(module.text)
    except SyntaxError:
        return None
    return Parsed(
        FrozenList(FrozenOrderedSet(named(tree, module.origin))),
        dynamic(tree, module.origin),
    )


def conftest(path: str) -> bool:
    return path == CONFTEST or path.endswith(f"/{CONFTEST}")


def within(folder: str, path: str) -> str:
    return path.removeprefix(f"{folder}/")


def located(root: str, found: Sequence[Located]) -> FrozenList[Module]:
    return FrozenList(
        Module(
            f"{root}/{item.path}",
            source(within(item.folder, item.path)),
            item.text,
        )
        for item in found
        if item.text is not None
    )


def edges_of(
    modules: Sequence[Module], found: Mapping[str, Parsed | None]
) -> FrozenOrderedDict[str, FrozenList[str]]:
    paths = FrozenOrderedDict(
        (module.origin.module, module.path) for module in reversed(modules)
    )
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


def unbounded(
    closure: FrozenOrderedSet[str],
    tests: FrozenOrderedSet[str],
    found: Mapping[str, Parsed | None],
) -> bool:
    return any(
        (parsing := found.get(path)) is None or parsing.dynamic
        for path in closure
        if path in tests
    )


def reached(
    modules: Sequence[Module], sources: Sequence[str], tests: Sequence[str]
) -> FrozenOrderedDict[str, FrozenList[str]]:
    found = FrozenOrderedDict(
        (module.path, parsed(module)) for module in modules
    )
    edges = edges_of(modules, found)
    testing = FrozenOrderedSet(tests)
    shared = FrozenOrderedSet(path for path in tests if conftest(path))
    closures = FrozenOrderedDict(
        (test, reach(FrozenOrderedSet((test,)) | shared, edges))
        for test in tests
        if not conftest(test)
    )
    return FrozenOrderedDict(
        (test, FrozenList(path for path in sources if path in closure))
        for test, closure in closures.items()
        if not unbounded(closure, testing, found)
    )
