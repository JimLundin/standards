from ast import Attribute, Import, Module, parse, walk
from sys import stdlib_module_names
from typing import Final
lazy from collections.abc import Iterator, Mapping
lazy from collections.abc import Set as AbstractSet

from checks.base.exceptions import RULES
from checks.base.imports import source
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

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
    statement: Import, owned: AbstractSet[str]
) -> Iterator[tuple[str, str]]:
    for alias in statement.names:
        local, module = imported_module(alias)
        if module.partition(".")[0] in owned:
            yield local, module


def module_names(
    tree: Module, owned: AbstractSet[str]
) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(
        bound
        for node in walk(tree)
        if isinstance(node, Import)
        for bound in plain_modules(node, owned)
    )


def reach(node: Attribute, module: str) -> Finding:
    return Finding(
        node.lineno,
        node.col_offset,
        RULES,
        (
            f"`{module}.{node.attr}` reaches `{node.attr}` through its module;"
            f" fix: `from {module} import {node.attr}`"
        ),
        scope=IMPORT_THE_NAME,
    )


def prefixes(module: str) -> Iterator[str]:
    parts = module.split(".")
    yield from (".".join(parts[:end]) for end in range(1, len(parts) + 1))


def reached_module(
    node: Attribute, names: Mapping[str, str], modules: AbstractSet[str]
) -> str | None:
    base, _, rest = (dotted(node.value) or "").partition(".")
    if (module := names.get(base)) is None:
        return None
    found = f"{module}.{rest}" if rest else module
    return found if found in modules else None


def reaches(
    tree: Module, names: Mapping[str, str], modules: AbstractSet[str]
) -> Iterator[Finding]:
    for node in walk(tree):
        match node:
            case Attribute(attr=attribute) if (
                (module := reached_module(node, names, modules)) is not None
                and (name := f"{module}.{attribute}") not in LIVE_SLOTS
                and name not in modules
            ):
                yield reach(node, module)
            case _:
                pass


def module_findings(
    path: str, text: str, owned: AbstractSet[str]
) -> Iterator[Finding]:
    tree = parse(text, filename=path)
    names = module_names(tree, owned)
    known = FrozenOrderedSet((
        *(prefix for module in names.values() for prefix in prefixes(module)),
        *(
            prefix
            for node in walk(tree)
            if isinstance(node, Import)
            for alias in node.names
            for prefix in prefixes(alias.name)
        ),
    ))
    yield from reaches(tree, names, known)


def module_reaches(
    sources: Mapping[str, str],
) -> FrozenList[tuple[str, Finding]]:
    owned = FrozenOrderedSet((
        *stdlib_module_names,
        *(source(path).module.partition(".")[0] for path in sources),
    ))
    return FrozenList(
        (path, finding)
        for path, text in sources.items()
        for finding in module_findings(path, text, owned)
    )
