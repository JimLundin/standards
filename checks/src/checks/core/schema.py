from datetime import date, datetime, time
from typing import Annotated
lazy from collections.abc import Mapping, Sequence

from pydantic import BeforeValidator, ConfigDict, Field, RootModel, with_config

from checks.core.values import Schema

closed_record = with_config(ConfigDict(extra="forbid"))


type JsonValue = (
    bool
    | int
    | float
    | str
    | Sequence[JsonValue]
    | Mapping[str, JsonValue]
    | None
)
type TomlValue = (
    bool
    | int
    | float
    | str
    | datetime
    | date
    | time
    | list[TomlValue]
    | dict[str, TomlValue]
)


def invalid_toml_value(_: object) -> None:
    return None


type Recoverable[T] = Annotated[
    T | Annotated[None, BeforeValidator(invalid_toml_value)],
    Field(union_mode="left_to_right"),
]


class JsonRoot[T](RootModel[T]):
    pass


STRINGS: Schema[list[str]] = Schema("list[str]")
JSON_TABLE: Schema[dict[str, JsonValue]] = Schema("dict[str, JsonValue]")
JSONC_TABLE: Schema[dict[str, JsonValue]] = Schema(
    "commented dict[str, JsonValue]", "jsonc"
)
