from datetime import date, datetime, time
from typing import Annotated, Final, Never, TypeIs, final
lazy from collections.abc import Mapping, Sequence

from pydantic import BeforeValidator, ConfigDict, Field, with_config
from pydantic.alias_generators import to_camel
from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
from standards_runtime.records import record
from standards_runtime.results import Err, Ok, Result

closed_record: Final = with_config(ConfigDict(extra="forbid"))
camel_record: Final = with_config(ConfigDict(alias_generator=to_camel))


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
    | Sequence[TomlValue]
    | Mapping[str, TomlValue]
)


def invalid_toml_value(_: object) -> None:
    return None


type Recoverable[T] = Annotated[
    T | Annotated[None, BeforeValidator(invalid_toml_value)],
    Field(union_mode="left_to_right"),
]


@final
@record
class Malformed:
    message: str


@final
@record
class Schema[T]:
    name: str
    form: str = "json"


@final
@record
class Wanted:
    schema: Schema[object]
    text: str


type Records = FrozenOrderedDict[Wanted, object]


def is_mapping(value: object) -> TypeIs[Mapping[object, object]]:
    return isinstance(value, Mapping)


def is_schema_sequence(value: object) -> TypeIs[Sequence[object]]:
    return isinstance(value, list | tuple)


def allows_untyped(value: object) -> bool:
    if is_mapping(value):
        added_fields_are_untyped = (
            value.get("extra_behavior") == "allow"
            and value.get("extras_schema") is None
        )
        return (
            value.get("type") == "any"
            or added_fields_are_untyped
            or any(map(allows_untyped, value.values()))
        )
    return is_schema_sequence(value) and any(map(allows_untyped, value))


@final
@record
class Refusal:
    origin: str
    name: str
    count: int


def leading(location: object) -> object:
    return next(iter(location), None) if is_schema_sequence(location) else None


def refusal_message(
    refusal: Refusal, *, fields: object, locations: Sequence[object]
) -> str:
    present = (
        fields if is_mapping(fields) else FrozenOrderedDict[object, object]()
    )
    named_fields = FrozenOrderedSet(
        field
        for location in locations
        if isinstance(field := leading(location), str) and field in present
    )
    location = f" in {', '.join(named_fields)}" if named_fields else ""
    noun = "error" if refusal.count == 1 else "errors"
    return (
        f"Invalid {refusal.origin} for {refusal.name}{location}"
        f" ({refusal.count} validation {noun})"
    )


def valid[T](
    record: T | Malformed, *, origin: str = ""
) -> Result[T, Malformed]:
    if isinstance(record, Malformed):
        message = f"{origin}: {record.message}" if origin else record.message
        return Err(error=Malformed(message=message))
    return Ok(value=record)


def all_valid[T](
    results: Sequence[Result[T, Malformed]],
) -> Result[FrozenList[T], Malformed]:
    failure = next(
        (result for result in results if isinstance(result, Err)), None
    )
    if failure is not None:
        return failure
    return Ok(
        value=FrozenList(
            result.value for result in results if isinstance(result, Ok)
        )
    )


def all_decoded[T](
    items: Sequence[T | Malformed],
) -> Result[FrozenList[T], Malformed]:
    failure = next(
        (item for item in items if isinstance(item, Malformed)), None
    )
    if failure is not None:
        return Err(error=failure)
    return Ok(
        value=FrozenList(
            item for item in items if not isinstance(item, Malformed)
        )
    )


def valid_by_key[K, T](
    results: Mapping[K, Result[T, Malformed]],
) -> Result[FrozenOrderedDict[K, T], Malformed]:
    failure = next(
        (result for result in results.values() if isinstance(result, Err)), None
    )
    if failure is not None:
        return failure
    return Ok(
        value=FrozenOrderedDict(
            (key, result.value)
            for key, result in results.items()
            if isinstance(result, Ok)
        )
    )


def valid_entries[K, T](
    found: Mapping[K, T | Malformed],
) -> Result[FrozenOrderedDict[K, T], Malformed]:
    failure = next(
        (value for value in found.values() if isinstance(value, Malformed)),
        None,
    )
    if failure is not None:
        return Err(error=failure)
    return Ok(
        value=FrozenOrderedDict(
            (key, value)
            for key, value in found.items()
            if not isinstance(value, Malformed)
        )
    )


ABSENT: Final = object()
EMPTY_MAPPING: Final = FrozenOrderedDict[str, Never]()


def is_record[T](
    record: object, *, records: Records, schema: Schema[T], source: str
) -> TypeIs[T | Malformed]:
    return records.get(Wanted(schema=schema, text=source), ABSENT) is record


def decoded[T](
    records: Records, *, schema: Schema[T], source: str
) -> T | Malformed:
    record = records.get(Wanted(schema=schema, text=source))
    if not is_record(record, records=records, schema=schema, source=source):
        return Malformed(message=f"{schema.name} was not staged")
    return record


def accepted[T](
    records: Records, *, schema: Schema[T], source: str, origin: str = ""
) -> Result[T, Malformed]:
    return valid(decoded(records, schema=schema, source=source), origin=origin)


def recorded[T](
    records: Records, *, schema: Schema[T], source: str | None
) -> T | Malformed | None:
    return (
        decoded(records, schema=schema, source=source)
        if source is not None
        else None
    )


def sought(schema: Schema[object], *sources: str | None) -> FrozenList[Wanted]:
    return FrozenList(
        Wanted(schema=schema, text=source)
        for source in sources
        if source is not None
    )


JSON_TABLE: Final[Schema[dict[str, JsonValue]]] = Schema(
    name="dict[str, JsonValue]"
)
JSONC_TABLE: Final[Schema[dict[str, JsonValue]]] = Schema(
    name="commented dict[str, JsonValue]", form="jsonc"
)
