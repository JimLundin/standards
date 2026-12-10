from typing import Final, assert_never, final
lazy from collections.abc import Container, Sequence

from standards_runtime.collections import FrozenList
from standards_runtime.records import record


@final
@record
class ItemName:
    segments: FrozenList[str]

    def dotted(self) -> str:
        return ".".join(self.segments)


@final
@record
class Unnamed:
    pass


type FindingItem = ItemName | Unnamed

UNNAMED: Final = Unnamed()


def item_at(segments: Sequence[str]) -> FindingItem:
    return ItemName(segments=FrozenList(segments)) if segments else UNNAMED


def listed(item: FindingItem, *, names: Container[str]) -> bool:
    match item:
        case ItemName():
            return item.dotted() in names
        case Unnamed():
            return False
        case _:
            assert_never(item)
