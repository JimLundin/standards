from ast import AST, Attribute, Import, Module, parse, walk
from typing import Final
lazy from collections.abc import Container, Iterator, Mapping, Sequence

from checks.base.exceptions import RULES
from checks.base.imports import source
from checks.base.items import UNNAMED
from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)

from standards_python.rules.data_index import imported_module
from standards_python.rules.python_source import Finding, dotted

IMPORT_THE_NAME: Final = "import-the-name"
LIVE_SLOTS: Final = FrozenOrderedSet((
    "os.environ",
    "sys.argv",
    "sys.path",
    "sys.stderr",
    "sys.stdin",
    "sys.stdout",
))


def plain_modules(
    statement: Import, *, owned: Container[str]
) -> Iterator[tuple[str, str]]:
    for alias in statement.names:
        local, module = imported_module(alias)
        top, _, _ = module.partition(".")
        if top in owned:
            yield local, module


def module_names(
    tree: Module, *, owned: Container[str]
) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(
        bound
        for node in walk(tree)
        if isinstance(node, Import)
        for bound in plain_modules(node, owned=owned)
    )


def reach(node: Attribute, *, module: str) -> Finding:
    return Finding(
        item=UNNAMED,
        line=node.lineno,
        column=node.col_offset,
        code=RULES,
        message=(
            f"`{module}.{node.attr}` reaches `{node.attr}` through its module;"
            f" fix: `from {module} import {node.attr}`"
        ),
        scope=IMPORT_THE_NAME,
    )


def prefixes(module: str) -> Iterator[str]:
    parts = module.split(".")
    yield from (".".join(parts[:end]) for end in range(1, len(parts) + 1))


def reached_module(
    node: Attribute, *, names: Mapping[str, str], modules: Container[str]
) -> str | None:
    base, _, rest = (dotted(node.value) or "").partition(".")
    match names.get(base):
        case str() as module:
            found = f"{module}.{rest}" if rest else module
            return found if found in modules else None
        case _:
            return None


def reaches(
    tree: Module, *, names: Mapping[str, str], modules: Container[str]
) -> Iterator[Finding]:
    for node in walk(tree):
        match node:
            case Attribute(attr=attribute) if (
                (module := reached_module(node, names=names, modules=modules))
                is not None
                and (name := f"{module}.{attribute}") not in LIVE_SLOTS
                and name not in modules
            ):
                yield reach(node, module=module)
            case _:
                pass


def import_prefixes(node: AST) -> Iterator[str]:
    if isinstance(node, Import):
        yield from (
            prefix for alias in node.names for prefix in prefixes(alias.name)
        )


def module_findings(
    path: str, *, text: str, owned: Container[str]
) -> Iterator[Finding]:
    tree = parse(text, filename=path)
    names = module_names(tree, owned=owned)
    known = FrozenOrderedSet((
        *(prefix for module in names.values() for prefix in prefixes(module)),
        *(prefix for node in walk(tree) for prefix in import_prefixes(node)),
    ))
    yield from reaches(tree, names=names, modules=known)


def package_of(path: str) -> str:
    package, _, _ = source(path).module.partition(".")
    return package


def module_reaches(
    sources: Mapping[str, str], *, standard: Sequence[str]
) -> FrozenList[tuple[str, Finding]]:
    owned = FrozenOrderedSet((*standard, *map(package_of, sources)))
    return FrozenList(
        (path, finding)
        for path, text in sources.items()
        for finding in module_findings(path, text=text, owned=owned)
    )
