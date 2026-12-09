import re
import tomllib
from functools import cache
from typing import Final, Protocol
lazy from collections.abc import Callable, Mapping, Sequence

from ordered.types import FrozenList
from pydantic import TypeAdapter, ValidationError
lazy import yaml

from checks.base.jsonc import STRING, json_source
from checks.base.schema import (
    JsonValue,
    Malformed,
    Refusal,
    allows_untyped,
    refusal_message,
)

NON_JSON_NUMBER: Final = re.compile(rf"{STRING}|(?P<number>NaN|-?Infinity)")
BOOL: Final = "tag:yaml.org,2002:bool"
CORE_BOOL: Final = re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$")


@cache
def _adapter[T](schema: type[T]) -> TypeAdapter[T] | Malformed:
    compiled = TypeAdapter(schema)
    if allows_untyped(compiled.core_schema):
        return Malformed(
            f"The schema for {schema.__name__} allows untyped values"
        )
    return compiled


def _validation_message[T](
    origin: str, schema: type[T], error: ValidationError
) -> str:
    fields: object = getattr(schema, "__annotations__", None)
    details = error.errors(
        include_context=False, include_input=False, include_url=False
    )
    return refusal_message(
        Refusal(origin, schema.__name__, error.error_count()),
        fields,
        FrozenList(detail.get("loc") for detail in details),
    )


def decode_json[T](text: str, schema: type[T]) -> T | Malformed:
    if any(
        match.lastgroup == "number" for match in NON_JSON_NUMBER.finditer(text)
    ):
        return Malformed("Invalid JSON number literal")
    adapter = _adapter(schema)
    if isinstance(adapter, Malformed):
        return adapter
    try:
        return adapter.validate_json(text, strict=True)
    except ValidationError as error:
        return Malformed(_validation_message("JSON", schema, error))


def validate[T](value: object, schema: type[T]) -> T | Malformed:
    adapter = _adapter(schema)
    if isinstance(adapter, Malformed):
        return adapter
    try:
        return adapter.validate_python(value, strict=True)
    except ValidationError as error:
        return Malformed(_validation_message("data", schema, error))


def decode_toml[T](text: str, schema: type[T]) -> T | Malformed:
    try:
        contents: object = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        return Malformed(
            f"Invalid TOML at line {error.lineno}, column {error.colno}"
        )
    return validate(contents, schema)


type Resolvers = Mapping[str, Sequence[tuple[str, re.Pattern[str]]]]


class YamlLoad(Protocol):
    def __call__(
        self, stream: str, loader: type[yaml.SafeLoader], /
    ) -> object: ...


def _core_loader(implicit: Resolvers) -> type[yaml.SafeLoader]:
    resolvers = {
        first: [
            (tag, CORE_BOOL if tag == BOOL else pattern)
            for tag, pattern in found
        ]
        for first, found in implicit.items()
    }
    return type(
        "CoreLoader", (yaml.SafeLoader,), {"yaml_implicit_resolvers": resolvers}
    )


@cache
def _yaml_loader() -> type[yaml.SafeLoader]:
    return _core_loader(yaml.SafeLoader.yaml_implicit_resolvers)


def _yaml_contents(load: YamlLoad, text: str) -> object:
    return load(text, _yaml_loader())


def decode_yaml[T](text: str, schema: type[T]) -> T | Malformed:
    try:
        contents = _yaml_contents(yaml.load, text)
    except yaml.YAMLError:
        return Malformed("Invalid YAML")
    return validate(contents, schema)


def decode_jsonc[T](text: str, schema: type[T]) -> T | Malformed:
    return decode_json(json_source(text), schema)


@cache
def _plain() -> TypeAdapter[JsonValue]:
    return TypeAdapter(JsonValue)


def decode_data[T](text: str, schema: type[T]) -> T | Malformed:
    try:
        value = _plain().validate_json(text)
    except ValidationError:
        return Malformed("Invalid JSON")
    return validate(value, schema)


def optional[T](
    decode: Callable[[str, type[T]], T | Malformed],
    text: str | None,
    schema: type[T],
) -> T | Malformed | None:
    return decode(text, schema) if text is not None else None
