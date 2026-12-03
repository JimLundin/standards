import re
import tomllib
from datetime import date, datetime, time
from functools import cache
from typing import Annotated, TypeIs, cast
lazy from collections.abc import Callable, Mapping, Sequence

from pydantic import (
    BeforeValidator,
    ConfigDict,
    Field,
    RootModel,
    TypeAdapter,
    ValidationError,
    with_config,
)
from pydantic.alias_generators import to_camel
lazy import yaml

from checks.base.jsonc import STRING, json_source

closed_record = with_config(ConfigDict(extra="forbid"))
camel_record = with_config(ConfigDict(alias_generator=to_camel))

NON_JSON_NUMBER = re.compile(rf"{STRING}|(?P<number>NaN|-?Infinity)")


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


class DecodeError(ValueError):
    pass


def is_mapping(value: object) -> TypeIs[Mapping[object, object]]:
    return isinstance(value, dict)


def is_schema_sequence(value: object) -> TypeIs[Sequence[object]]:
    return isinstance(value, list | tuple)


def contains_untyped(value: object) -> bool:
    if is_mapping(value):
        added_fields_are_untyped = (
            value.get("extra_behavior") == "allow"
            and value.get("extras_schema") is None
        )
        return (
            value.get("type") == "any"
            or added_fields_are_untyped
            or any(map(contains_untyped, value.values()))
        )
    return is_schema_sequence(value) and any(map(contains_untyped, value))


@cache
def _adapter[T](schema: type[T]) -> TypeAdapter[T]:
    compiled = TypeAdapter(schema)
    if contains_untyped(compiled.core_schema):
        message = f"The schema for {schema.__name__} allows untyped values"
        raise DecodeError(message)
    return compiled


def _validation_message[T](
    origin: str, schema: type[T], error: ValidationError
) -> str:
    fields: object = getattr(schema, "__annotations__", None)
    count = error.error_count()
    details = error.errors(
        include_context=False, include_input=False, include_url=False
    )
    named_fields = dict.fromkeys(
        field
        for detail in details
        if is_schema_sequence(location := detail.get("loc"))
        and isinstance(field := next(iter(location), None), str)
        and is_mapping(fields)
        and field in fields
    )
    location = f" in {', '.join(named_fields)}" if named_fields else ""
    noun = "error" if count == 1 else "errors"
    return f"Invalid {origin} for {schema.__name__}{location} ({count} validation {noun})"


def decode_json[T](text: str, schema: type[T]) -> T:
    if any(
        match.lastgroup == "number" for match in NON_JSON_NUMBER.finditer(text)
    ):
        message = "Invalid JSON number literal"
        raise DecodeError(message)
    try:
        return _adapter(schema).validate_json(text, strict=True)
    except ValidationError as error:
        message = _validation_message("JSON", schema, error)
        raise DecodeError(message) from None


def validate[T](value: object, schema: type[T]) -> T:
    try:
        return _adapter(schema).validate_python(value, strict=True)
    except ValidationError as error:
        message = _validation_message("data", schema, error)
        raise DecodeError(message) from None


def decode_toml[T](text: str, schema: type[T]) -> T:
    try:
        contents: object = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        message = f"Invalid TOML at line {error.lineno}, column {error.colno}"
        raise DecodeError(message) from None
    return validate(contents, schema)


def decode_yaml[T](text: str, schema: type[T]) -> T:
    try:
        load = cast("Callable[[str], object]", yaml.safe_load)
        contents = load(text)
    except yaml.YAMLError:
        message = "Invalid YAML"
        raise DecodeError(message) from None
    return validate(contents, schema)


def decode_jsonc[T](text: str, schema: type[T]) -> T:
    return decode_json(json_source(text), schema)
