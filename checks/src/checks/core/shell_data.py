from typing import Literal

from ordered import FrozenList

from checks.core.decoding import decode_json

type UnitRecord = (
    tuple[Literal["unit"], str, str, str]
    | tuple[Literal["package"], str]
    | tuple[Literal["suite"], str, str]
    | tuple[Literal["problem"], str]
)
type SideRecord = tuple[Literal["sources", "tests"], str]


class InvalidShellDataError(ValueError):
    pass


def unit_records(text: str) -> FrozenList[UnitRecord]:
    return FrozenList(decode_json(text, list[UnitRecord]))


def side_records(text: str) -> FrozenList[SideRecord]:
    return FrozenList(decode_json(text, list[SideRecord]))


def paths(text: str) -> FrozenList[str]:
    return FrozenList(decode_json(text, list[str]))


def fields(kind: str, text: str) -> bytes:
    match kind:
        case "units":
            values = FrozenList(
                field for record in unit_records(text) for field in record
            )
        case "sides":
            values = FrozenList(
                field for record in side_records(text) for field in record
            )
        case "paths":
            values = paths(text)
        case _:
            raise InvalidShellDataError(kind)
    if any("\0" in value for value in values):
        message = "shell fields cannot contain NUL"
        raise InvalidShellDataError(message)
    return "".join(f"{value}\0" for value in values).encode()
