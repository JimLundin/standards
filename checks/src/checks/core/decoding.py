import tomllib
from datetime import date, datetime, time
from functools import cache
from typing import TypeIs
lazy from collections.abc import Mapping, Sequence

from pydantic import TypeAdapter, ValidationError

type JsonValue = (
    bool | int | float | str | list[JsonValue] | dict[str, JsonValue] | None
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


class DecodeError(ValueError):
    pass


def is_mapping(value: object) -> TypeIs[Mapping[object, object]]:
    return isinstance(value, dict)


def is_schema_sequence(value: object) -> TypeIs[Sequence[object]]:
    return isinstance(value, list | tuple)


def contains_untyped(value: object) -> bool:
    if is_mapping(value):
        return value.get("type") == "any" or any(
            map(contains_untyped, value.values())
        )
    return is_schema_sequence(value) and any(map(contains_untyped, value))


@cache
def adapter[T](schema: type[T]) -> TypeAdapter[T]:
    compiled = TypeAdapter(schema)
    if contains_untyped(compiled.core_schema):
        message = f"The schema for {schema.__name__} allows untyped values"
        raise DecodeError(message)
    return compiled


def decode_json[T](text: str, schema: type[T]) -> T:
    try:
        return adapter(schema).validate_json(text, strict=True)
    except ValidationError as error:
        message = (
            f"Invalid JSON for {schema.__name__} ({error.error_count()} errors)"
        )
        raise DecodeError(message) from None


def validate[T](value: object, schema: type[T]) -> T:
    try:
        return adapter(schema).validate_python(value, strict=True)
    except ValidationError as error:
        message = (
            f"Invalid data for {schema.__name__} ({error.error_count()} errors)"
        )
        raise DecodeError(message) from None


def decode_toml[T](text: str, schema: type[T]) -> T:
    try:
        contents: object = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        message = f"Invalid TOML at line {error.lineno}, column {error.colno}"
        raise DecodeError(message) from None
    return validate(contents, schema)
