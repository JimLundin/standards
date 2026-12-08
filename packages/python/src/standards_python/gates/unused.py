from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, cast

from checks.base.sides import side_of
from checks.base.values import posix, required
from ordered.types import FrozenList, FrozenOrderedSet

from standards_python.rules.keyed import keyed

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from checks.base.sides import Side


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


class Scan(Protocol):
    @property
    def exit_code(self) -> int: ...

    def scavenge(self, paths: Sequence[str]) -> None: ...

    def get_unused_code(self) -> list[Item]: ...


CORE = vars(import_module("vulture.core"))
NOQA = vars(import_module("vulture.noqa"))
IGNORED = cast(
    "Callable[[Path, str], bool]", required(CORE, "_ignore_variable")
)
ARGUMENT_CONFIDENCE = 100


def private(name: str) -> bool:
    return name.startswith("_") and not name.startswith("__") and name != "_"


def ignored_variable(filename: Path, name: str) -> bool:
    return IGNORED(filename, name) and not private(name)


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


def scanner() -> Scan:
    return cast("Callable[[], Scan]", required(CORE, "Vulture"))()


def resolved(path: str) -> str:
    return Path(path).resolve().as_posix()


def findings(
    side: Side,
    paths: Sequence[str],
    callers: Sequence[str] = (),
    loaded: Sequence[tuple[str, str]] = (),
) -> FrozenList[str] | None:
    CORE.update({
        "_is_test_file": no_test_file,
        "_ignore_variable": ignored_variable,
    })
    NOQA.update({"ignore_line": no_noqa})
    scan = scanner()
    checked = FrozenList(
        posix(file) for file in paths if side_of(posix(file)) == side
    )
    scan.scavenge(FrozenList((*checked, *callers)))
    if scan.exit_code:
        return None
    scanned = FrozenOrderedSet(map(resolved, (*checked, *callers)))
    reported = FrozenOrderedSet(map(resolved, checked))
    fields = keyed({
        path: Path(path).read_text(encoding="utf-8") for path in scanned
    })
    entered = FrozenOrderedSet((resolved(path), name) for path, name in loaded)
    return FrozenList(
        item.get_report()
        for item in scan.get_unused_code()
        if (found := resolved(str(item.filename))) in reported
        and (found, item.name) not in entered
        and (found, item.first_lineno, item.name) not in fields
        and not unused_argument(item)
    )
