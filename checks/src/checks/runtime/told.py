from dataclasses import dataclass

lazy from ordered.types import FrozenList


@dataclass(frozen=True, slots=True)
class Told:
    lines: FrozenList[str]
    status: int = 0
