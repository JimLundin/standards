import re
from functools import cache
from json import dumps
from re import MULTILINE
from typing import Final, Protocol, final, override
lazy from collections.abc import Callable

from pydantic import PydanticUserError, TypeAdapter, ValidationError
from std.collections import FrozenList, FrozenOrderedDict
from std.decode import validate
from std.result import Err, Ok, Result
from std.schema import JsonValue, Malformed
lazy import yaml

from checks.base.schema import Refusal, allows_untyped, refusal_message

BOOL: Final = "tag:yaml.org,2002:bool"
CORE_BOOL: Final = re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$")
ENV_LINE: Final = re.compile(r"^([A-Z_]+)=(.*)$", MULTILINE)


class Decode(Protocol):
    def __call__[T](
        self, text: str, *, schema: type[T]
    ) -> Result[T, Malformed]: ...


@cache
def _adapter[T](schema: type[T]) -> Result[TypeAdapter[T], Malformed]:
    try:
        compiled = TypeAdapter(schema)
    except PydanticUserError as error:
        return Err(
            error=Malformed(
                message=f"The schema for {schema.__name__} doesn't compile: {error}"
            )
        )
    if allows_untyped(compiled.core_schema):
        return Err(
            error=Malformed(
                message=f"The schema for {schema.__name__} allows untyped values"
            )
        )
    return Ok(value=compiled)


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


def _validated_json[T](
    text: str, *, schema: type[T], origin: str
) -> Result[T, Malformed]:
    adapter: Result[TypeAdapter[T], Malformed] = _adapter(schema)
    if isinstance(adapter, Err):
        return adapter
    try:
        return Ok(value=adapter.value.validate_json(text, strict=True))
    except ValidationError as error:
        return Err(
            error=Malformed(
                message=_validation_message(origin, schema=schema, error=error)
            )
        )


def decode_env[T](text: str, *, schema: type[T]) -> Result[T, Malformed]:
    lines = FrozenOrderedDict(ENV_LINE.findall(text))
    return _validated_json(
        dumps(lines, default=dict), schema=schema, origin="env file"
    )


type YamlLoad = Callable[[str, type[yaml.SafeLoader]], object]


class Resolving(Protocol):
    def resolve(
        self,
        kind: type[yaml.Node],
        value: str | None,
        implicit: tuple[bool, bool],
        /,
    ) -> str: ...


def _core_tag(
    base: Resolving,
    *,
    kind: type[yaml.Node],
    value: str | None,
    implicit: tuple[bool, bool],
) -> str:
    tag = base.resolve(kind, value, implicit)
    loose = value is not None and CORE_BOOL.match(value) is None
    return (
        yaml.resolver.BaseResolver.DEFAULT_SCALAR_TAG
        if tag == BOOL and loose
        else tag
    )


@cache
def _yaml_loader() -> type[yaml.SafeLoader]:
    @final
    class CoreLoader(yaml.SafeLoader):
        @override
        def resolve(
            self,
            kind: type[yaml.Node],
            value: str | None,
            implicit: tuple[bool, bool],
        ) -> str:
            return _core_tag(super(), kind=kind, value=value, implicit=implicit)

    return CoreLoader


def _yaml_contents(load: YamlLoad, *, text: str) -> object:
    return load(text, _yaml_loader())


def decode_yaml[T](text: str, *, schema: type[T]) -> Result[T, Malformed]:
    try:
        contents = _yaml_contents(yaml.load, text=text)
    except yaml.YAMLError:
        return Err(error=Malformed(message="Invalid YAML"))
    return validate(contents, schema=schema)


def decode_data[T](text: str, *, schema: type[T]) -> Result[T, Malformed]:
    plain = _adapter(JsonValue)
    if isinstance(plain, Err):
        return plain
    try:
        value = plain.value.validate_json(text)
    except ValidationError:
        return Err(error=Malformed(message="Invalid JSON"))
    return validate(value, schema=schema)
