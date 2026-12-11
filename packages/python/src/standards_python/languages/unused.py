import re
from ast import (
    AnnAssign,
    Assign,
    AsyncFunctionDef,
    ClassDef,
    FunctionDef,
    Name,
    Store,
    TypeAlias,
    parse,
    stmt,
    walk,
)
from importlib import import_module
from inspect import getmembers
from pathlib import Path
from pkgutil import get_data
from re import IGNORECASE
from typing import Final, Protocol, final, runtime_checkable
lazy from collections.abc import Container, Iterator, Mapping, Sequence

from checks.base.imports import source
from checks.base.values import Outcome, normalized, posix
from std.collections import FrozenList, FrozenOrderedDict, FrozenOrderedSet
from std.record import record
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.sides import Side

from standards_python.rules.catalog import PYTHON_CODE
from standards_python.rules.dependencies import entry_loaded
from standards_python.rules.keyed import KeyedField, keyed
from standards_python.rules.pyproject import Standards, tools_of
from standards_python.rules.vulture import Swept, swept_outcome, vulture_paths
lazy from standards_python.rules.pyproject import Pyproject


class Item(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def confidence(self) -> int: ...

    @property
    def message(self) -> str: ...

    @property
    def filename(self) -> Path: ...

    @property
    def first_lineno(self) -> int: ...


@runtime_checkable
class Scan(Protocol):
    @property
    def exit_code(self) -> int: ...

    @property
    def defined_imports(self) -> list[Item]: ...

    @property
    def used_names(self) -> Container[str]: ...

    def scan(self, code: str, filename: Path) -> None: ...

    def get_unused_code(self) -> list[Item]: ...


def public(name: str) -> object:
    found = FrozenOrderedDict[str, object](getmembers(import_module("vulture")))
    match found.get(name):
        case None:
            message = f"vulture has no {name}"
            raise ImportError(message)
        case value:
            return value


VULTURE: Final = public("Vulture")
VARIABLE_CONFIDENCE: Final = 60
PACKAGE: Final = "__init__.py"
NOQA: Final = re.compile(r"# noqa", IGNORECASE)


@final
@record
class Unused:
    path: str
    line: int
    name: str
    message: str
    confidence: int


def private(name: str) -> bool:
    return name.startswith("_") and not name.startswith("__") and name != "_"


def defined(node: stmt) -> Iterator[str]:
    match node:
        case (
            ClassDef(name=name)
            | FunctionDef(name=name)
            | AsyncFunctionDef(name=name)
        ):
            yield name
        case AnnAssign(target=Name(id=name)) | TypeAlias(name=Name(id=name)):
            yield name
        case Assign(targets=targets):
            yield from (
                target.id for target in targets if isinstance(target, Name)
            )
        case _:
            return


def exported(body: Sequence[stmt]) -> Iterator[str]:
    for node in body:
        for name in defined(node):
            if not private(name):
                yield name
        if isinstance(node, ClassDef) and not private(node.name):
            yield from exported(node.body)


def loaded_names(
    declared: Pyproject, *, paths: Sequence[str], sources: Mapping[str, str]
) -> FrozenList[tuple[str, str]]:
    standards = tools_of(declared).get("standards", Standards())
    interfaces = standards.get("interfaces", ())
    return FrozenList((
        *entry_loaded(declared, paths=paths),
        *(
            (path, name)
            for path in paths
            if source(posix(path)).module in interfaces
            and (text := sources.get(path)) is not None
            for name in exported(parse(text).body)
        ),
    ))


def neutral_path(index: int, *, path: str) -> Path:
    module = PACKAGE if Path(path).name == PACKAGE else "module.py"
    return Path("/", str(index), module)


def stores_private(node: Name) -> bool:
    return isinstance(node.ctx, Store) and private(node.id)


def private_variables(path: str, *, text: str) -> FrozenList[Unused]:
    return FrozenList(
        Unused(
            path=path,
            line=node.lineno,
            name=node.id,
            message=f"unused variable '{node.id}'",
            confidence=VARIABLE_CONFIDENCE,
        )
        for node in walk(parse(text))
        if isinstance(node, Name) and stores_private(node)
    )


def kept(
    item: Unused,
    *,
    reported: Container[str],
    entered: Container[tuple[str, str]],
    fields: Container[KeyedField],
) -> bool:
    return (
        item.path in reported
        and (item.path, item.name) not in entered
        and KeyedField(path=item.path, line=item.line, name=item.name)
        not in fields
    )


def report(item: Unused) -> str:
    return (
        f"{item.path}:{item.line}: {item.message}"
        f" ({item.confidence}% confidence)"
    )


def scanner() -> Scan | None:
    scan = VULTURE() if callable(VULTURE) else None
    return scan if isinstance(scan, Scan) else None


def whitelist(path: Path) -> bytes | None:
    try:
        return get_data("vulture", path.as_posix())
    except OSError:
        return None


def whitelisted(scan: Scan) -> None:
    for name in FrozenOrderedSet(item.name for item in scan.defined_imports):
        path = Path("whitelists") / f"{name}_whitelist.py"
        if data := whitelist(path):
            scan.scan(data.decode("utf-8"), filename=path)


def unsuppressed(text: str) -> str:
    return NOQA.sub("#-noqa", text)


def scanned_all(scan: Scan, *, sources: Mapping[str, str]) -> None:
    for index, (path, text) in enumerate(sources.items()):
        scan.scan(unsuppressed(text), filename=neutral_path(index, path=path))
    whitelisted(scan)


def unused_code(
    scan: Scan, *, sources: Mapping[str, str]
) -> FrozenList[Unused]:
    paths = FrozenOrderedDict(
        (neutral_path(index, path=path), path)
        for index, path in enumerate(sources)
    )
    scanned = FrozenList(
        Unused(
            path=path,
            line=item.first_lineno,
            name=item.name,
            message=item.message,
            confidence=item.confidence,
        )
        for item in scan.get_unused_code()
        if (path := paths.get(item.filename)) is not None
    )
    hidden = FrozenList(
        variable
        for path, text in sources.items()
        for variable in private_variables(path, text=text)
        if variable.name not in scan.used_names
    )
    return FrozenList(
        sorted(
            FrozenOrderedSet((*scanned, *hidden)),
            key=lambda item: (item.path.lower(), item.line),
        )
    )


def sided(paths: Sequence[str], *, side: Side) -> FrozenList[str]:
    return FrozenList(
        posix(file) for file in paths if PYTHON_CODE.side(posix(file)) == side
    )


def read_from(
    sources: Mapping[str, str], *, paths: Sequence[str]
) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(
        (normalized(path), text)
        for path in paths
        if (text := sources.get(path)) is not None
    )


def findings(
    side: Side,
    *,
    paths: Sequence[str],
    sources: Mapping[str, str],
    callers: Sequence[str] = (),
    loaded: Sequence[tuple[str, str]] = (),
) -> FrozenList[str] | None:
    scan = scanner()
    if scan is None:
        return None
    checked = sided(paths, side=side)
    scanned = read_from(sources, paths=(*checked, *callers))
    scanned_all(scan, sources=scanned)
    if scan.exit_code:
        return None
    reported = FrozenOrderedSet(map(normalized, checked))
    fields = keyed(scanned)
    entered = FrozenOrderedSet(
        (normalized(path), name) for path, name in loaded
    )
    return FrozenList(
        report(item)
        for item in unused_code(scan, sources=scanned)
        if kept(item, reported=reported, entered=entered, fields=fields)
    )


@final
@record
class Reach:
    callers: FrozenList[str]
    tests: FrozenList[str] | None
    loaded: FrozenList[tuple[str, str]]


def swept(
    side: Side,
    *,
    paths: Sequence[str],
    reach: Reach,
    sources: Mapping[str, str],
    excepted: Exceptions,
) -> Outcome:
    found = findings(
        side,
        paths=paths,
        sources=sources,
        callers=reach.callers,
        loaded=reach.loaded,
    )
    if found is None:
        return Outcome(status=1)
    other = (
        findings(
            "tests",
            paths=paths,
            sources=sources,
            callers=reach.tests,
            loaded=reach.loaded,
        )
        if reach.tests is not None
        else None
    )
    report = "".join(f"{line}\n" for line in found)
    return swept_outcome(
        Swept(side=side, paths=FrozenList(paths), report=report, other=other),
        texts=read_from(
            sources, paths=vulture_paths(paths, exceptions=excepted)
        ),
        exceptions=excepted,
        paired=reach.tests is not None,
    )
