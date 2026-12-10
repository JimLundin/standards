from functools import cache
from re import Pattern
from re import compile as regex
from tomllib import TOMLDecodeError, loads
from typing import Final, Protocol
lazy from collections.abc import Callable, Mapping, Sequence

from pydantic import PydanticUserError, TypeAdapter, ValidationError
from standards_runtime.collections import FrozenList, FrozenOrderedDict
lazy import yaml

from checks.base.jsonc import STRING, json_source
from checks.base.schema import (
    JsonValue,
    Malformed,
    Refusal,
    allows_untyped,
    refusal_message,
)

NON_JSON_NUMBER: Final = regex(rf"{STRING}|(?P<number>NaN|-?Infinity)")
BOOL: Final = "tag:yaml.org,2002:bool"
CORE_BOOL: Final = regex(r"^(?:true|True|TRUE|false|False|FALSE)$")


class Decode(Protocol):
    def __call__[T](self, text: str, *, schema: type[T]) -> T | Malformed: ...


@cache
def _adapter[T](schema: type[T]) -> TypeAdapter[T] | Malformed:
    try:
        compiled = TypeAdapter(schema)
    except PydanticUserError as error:
        return Malformed(
            message=f"The schema for {schema.__name__} doesn't compile: {error}"
        )
    if allows_untyped(compiled.core_schema):
        return Malformed(
            message=f"The schema for {schema.__name__} allows untyped values"
        )
    return compiled


def _validation_message[T](
    origin: str, *, schema: type[T], error: ValidationError
) -> str:
    fields: object = getattr(schema, "__annotations__", None)
    details = error.errors(
        include_context=False, include_input=False, include_url=False
    )
    return refusal_message(
        Refusal(origin=origin, name=schema.__name__, count=error.error_count()),
        fields=fields,
        locations=FrozenList(detail.get("loc") for detail in details),
    )


def decode_json[T](text: str, *, schema: type[T]) -> T | Malformed:
    if any(
        match.lastgroup == "number" for match in NON_JSON_NUMBER.finditer(text)
    ):
        return Malformed(message="Invalid JSON number literal")
    adapter = _adapter(schema)
    if isinstance(adapter, Malformed):
        return adapter
    try:
        return adapter.validate_json(text, strict=True)
    except ValidationError as error:
        return Malformed(
            message=_validation_message("JSON", schema=schema, error=error)
        )


def validate[T](value: object, *, schema: type[T]) -> T | Malformed:
    adapter = _adapter(schema)
    if isinstance(adapter, Malformed):
        return adapter
    try:
        return adapter.validate_python(value, strict=True)
    except ValidationError as error:
        return Malformed(
            message=_validation_message("data", schema=schema, error=error)
        )


def decode_toml[T](text: str, *, schema: type[T]) -> T | Malformed:
    try:
        contents: object = loads(text)
    except TOMLDecodeError as error:
        return Malformed(
            message=f"Invalid TOML at line {error.lineno}, column {error.colno}"
        )
    return validate(contents, schema=schema)


type Resolvers = Mapping[str, Sequence[tuple[str, Pattern[str]]]]


type YamlLoad = Callable[[str, type[yaml.SafeLoader]], object]


def _core_loader(implicit: Resolvers) -> type[yaml.SafeLoader]:
    resolvers = FrozenOrderedDict(
        (
            first,
            FrozenList(
                (tag, CORE_BOOL if tag == BOOL else pattern)
                for tag, pattern in found
            ),
        )
        for first, found in implicit.items()
    )
    return type(
        "CoreLoader",
        (yaml.SafeLoader,),
        dict.fromkeys(("yaml_implicit_resolvers",), resolvers),
    )


@cache
def _yaml_loader() -> type[yaml.SafeLoader]:
    return _core_loader(yaml.SafeLoader.yaml_implicit_resolvers)


def _yaml_contents(load: YamlLoad, *, text: str) -> object:
    return load(text, _yaml_loader())


def decode_yaml[T](text: str, *, schema: type[T]) -> T | Malformed:
    try:
        contents = _yaml_contents(yaml.load, text=text)
    except yaml.YAMLError:
        return Malformed(message="Invalid YAML")
    return validate(contents, schema=schema)


def decode_jsonc[T](text: str, *, schema: type[T]) -> T | Malformed:
    return decode_json(json_source(text), schema=schema)


def decode_data[T](text: str, *, schema: type[T]) -> T | Malformed:
    plain = _adapter(JsonValue)
    if isinstance(plain, Malformed):
        return plain
    try:
        value = plain.validate_json(text)
    except ValidationError:
        return Malformed(message="Invalid JSON")
    return validate(value, schema=schema)


def optional[T](
    decode: Decode, *, text: str | None, schema: type[T]
) -> T | Malformed | None:
    return decode(text, schema=schema) if text is not None else None
