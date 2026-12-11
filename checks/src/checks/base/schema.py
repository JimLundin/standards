from typing import Final, Literal, Never, TypeIs, final
lazy from collections.abc import Mapping, Sequence

from pydantic import ConfigDict, with_config
from pydantic.alias_generators import to_camel
from std.collections import FrozenList, FrozenOrderedDict, FrozenOrderedSet
from std.record import record
from std.result import Err, Result
from std.schema import JsonValue, Malformed

closed_record: Final = with_config(ConfigDict(extra="forbid"))
camel_record: Final = with_config(ConfigDict(alias_generator=to_camel))


type Form = Literal["json", "toml", "yaml", "data"]


@final
@record
class Schema[T]:
    name: str
    form: Form = "json"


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


ABSENT: Final = object()
EMPTY_MAPPING: Final = FrozenOrderedDict[str, Never]()


def is_record[T](
    record: object, *, records: Records, schema: Schema[T], source: str
) -> TypeIs[Result[T, Malformed]]:
    return records.get(Wanted(schema=schema, text=source), ABSENT) is record


def decoded[T](
    records: Records, *, schema: Schema[T], source: str, origin: str = ""
) -> Result[T, Malformed]:
    record = records.get(Wanted(schema=schema, text=source))
    if not is_record(record, records=records, schema=schema, source=source):
        return Err(error=Malformed(message=f"{schema.name} was not staged"))
    match record:
        case Err(error=error) if origin:
            return Err(error=error.at(origin))
        case _:
            return record


def recorded[T](
    records: Records, *, schema: Schema[T], source: str | None
) -> Result[T, Malformed] | None:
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


JSON_TABLE: Final[Schema[Mapping[str, JsonValue]]] = Schema(
    name="dict[str, JsonValue]"
)
