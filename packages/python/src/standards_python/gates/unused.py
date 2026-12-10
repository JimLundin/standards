from importlib import import_module
from pathlib import Path
from pkgutil import get_data
from typing import Final, Protocol, final, runtime_checkable
lazy from collections.abc import Callable, Container, Mapping, Sequence
lazy from types import ModuleType

from checks.base.sides import side_of
from checks.base.values import Outcome, normalized, posix
from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
from standards_runtime.records import record
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.sides import Side

from standards_python.rules.keyed import KeyedField, keyed
from standards_python.rules.vulture import Swept, swept_outcome, vulture_paths


class Item(Protocol):
    @property
    def typ(self) -> str: ...

    @property
    def name(self) -> str: ...

    @property
    def confidence(self) -> int: ...

    @property
    def filename(self) -> Path: ...

    @property
    def first_lineno(self) -> int: ...

    def get_report(self) -> str: ...


@runtime_checkable
class Scan(Protocol):
    @property
    def exit_code(self) -> int: ...

    @property
    def defined_imports(self) -> list[Item]: ...

    def scan(self, code: str, filename: Path) -> None: ...

    def get_unused_code(self) -> list[Item]: ...


CORE: Final = import_module("vulture.core")
NOQA: Final = import_module("vulture.noqa")


def defined(module: ModuleType) -> Mapping[str, object]:
    return vars(module)


def hook(name: str) -> object:
    match defined(CORE).get(name):
        case None:
            message = f"vulture.core has no {name}"
            raise ImportError(message)
        case found:
            return found


IGNORED: Final = hook("_ignore_variable")
VULTURE: Final = hook("Vulture")
ARGUMENT_CONFIDENCE: Final = 100


def private(name: str) -> bool:
    return name.startswith("_") and not name.startswith("__") and name != "_"


def ignored_variable(name: str, *, filename: Path) -> bool:
    return (
        callable(IGNORED)
        and IGNORED(filename, name) is True
        and not private(name)
    )


def no_test_file(_: Path) -> bool:
    return False


def no_noqa(*_: object) -> bool:
    return False


def unused_argument(item: Item) -> bool:
    return (
        item.typ == "variable"
        and item.confidence == ARGUMENT_CONFIDENCE
        and private(item.name)
    )


def kept(
    item: Item,
    *,
    reported: Container[str],
    entered: Container[tuple[str, str]],
    fields: Container[KeyedField],
) -> bool:
    found = normalized(str(item.filename))
    return (
        found in reported
        and (found, item.name) not in entered
        and KeyedField(path=found, line=item.first_lineno, name=item.name)
        not in fields
        and not unused_argument(item)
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


def scanned_all(scan: Scan, *, sources: Mapping[str, str]) -> None:
    for path, text in sources.items():
        scan.scan(text, filename=Path(path))
    whitelisted(scan)


def sided(paths: Sequence[str], *, side: Side) -> FrozenList[str]:
    return FrozenList(
        posix(file) for file in paths if side_of(posix(file)) == side
    )


def read_from(
    sources: Mapping[str, str], *, paths: Sequence[str]
) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(
        (normalized(path), text)
        for path in paths
        if (text := sources.get(path)) is not None
    )


def hooked(*, ignore_variable: Callable[[Path, str], bool]) -> None:
    vars(CORE).update(
        _is_test_file=no_test_file, _ignore_variable=ignore_variable
    )
    vars(NOQA).update(ignore_line=no_noqa)


def findings(
    side: Side,
    *,
    paths: Sequence[str],
    sources: Mapping[str, str],
    callers: Sequence[str] = (),
    loaded: Sequence[tuple[str, str]] = (),
) -> FrozenList[str] | None:
    hooked(
        ignore_variable=lambda filename, name: ignored_variable(
            name, filename=filename
        )
    )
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
        item.get_report()
        for item in scan.get_unused_code()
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
