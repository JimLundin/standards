from importlib import import_module
from typing import TYPE_CHECKING, Protocol, cast

from ordered.types import FrozenList

from checks.core.sides import SIDES, side_of
from checks.core.values import operands, option, posix, required

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path


class Item(Protocol):
    @property
    def typ(self) -> str: ...

    @property
    def name(self) -> str: ...

    @property
    def confidence(self) -> int: ...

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


def findings(arguments: Sequence[str]) -> FrozenList[str] | None:
    CORE.update({
        "_is_test_file": no_test_file,
        "_ignore_variable": ignored_variable,
    })
    NOQA.update({"ignore_line": no_noqa})
    side = SIDES.get(option(arguments, "--side="))
    scan = scanner()
    scan.scavenge(
        FrozenList(
            file for file in operands(arguments) if side_of(posix(file)) == side
        )
    )
    if scan.exit_code:
        return None
    return FrozenList(
        item.get_report()
        for item in scan.get_unused_code()
        if not unused_argument(item)
    )
