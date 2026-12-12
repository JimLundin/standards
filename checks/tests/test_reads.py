from typing import Final

from librarian.core.keys import CheckName, Key, Part
from librarian.core.tree import ROOT
from std.collections import FrozenList, FrozenOrderedSet

from checks.plan.reads import (
    Keyed,
    Passes,
    Recorded,
    Subject,
    Unit,
    Unrecorded,
    WholePart,
    item_path,
    setting_path,
)

UNIT: Final[Unit[Subject]] = Unit(
    check=CheckName("python lint"), subject=WholePart(part=Part(path=ROOT))
)
OLD: Final = Keyed(unit=UNIT, key=Key("a"))
NEW: Final = Keyed(unit=UNIT, key=Key("b"))


def test_a_unit_is_recorded_only_when_its_key_has_a_pass() -> None:
    passes = Passes(
        keyed=FrozenList((OLD, NEW)), recorded=FrozenOrderedSet((Key("a"),))
    )

    assert (passes.standing(OLD), passes.standing(NEW)) == (
        Recorded(),
        Unrecorded(),
    )


def test_a_setting_path_names_each_table_in_turn() -> None:
    assert (str(setting_path("workspace", "lints")), str(setting_path())) == (
        "workspace.lints",
        "",
    )


def test_an_item_path_names_one_item_of_a_table() -> None:
    assert str(item_path("package", item="std")) == "package[std]"
