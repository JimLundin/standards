from dataclasses import dataclass
from json import dumps
from typing import Final, TypedDict, final
lazy from collections.abc import Container, Iterator, Mapping, Sequence

from checks.base.schema import JsonValue, Records, Schema, Wanted, accepted
from standards_runtime.ordered import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)

FORMATS: Final = FrozenOrderedSet((61,))


@final
@dataclass(frozen=True, slots=True)
class RustdocEnvelope:
    format_version: int | None = None


@final
@dataclass(frozen=True, slots=True)
class RustdocSpan:
    filename: str = "?"
    begin: Sequence[JsonValue] = ()


@final
@dataclass(frozen=True, slots=True)
class RustdocPath:
    path: Sequence[JsonValue] = ()


@final
@dataclass(frozen=True, slots=True)
class TypeOwner:
    generics: JsonValue = None


@final
@dataclass(frozen=True, slots=True)
class TypeAlias:
    generics: JsonValue = None
    type: JsonValue = None


class TraitReference(TypedDict, total=False, extra_items=JsonValue):
    id: int | str
    path: str
    args: JsonValue


class BoundPayload(TypedDict, extra_items=JsonValue):
    trait: TraitReference


class ObjectPayload(TypedDict, extra_items=JsonValue):
    traits: Sequence[BoundPayload]


@final
@dataclass(frozen=True, slots=True)
class Implementation:
    generics: JsonValue = None
    trait: TraitReference | None = None
    items: Sequence[int | str] = ()
    is_synthetic: bool = False
    blanket_impl: JsonValue = None


@final
@dataclass(frozen=True, slots=True)
class Signature:
    inputs: JsonValue = None


@final
@dataclass(frozen=True, slots=True)
class FunctionHeader:
    is_async: bool = False


@final
@dataclass(frozen=True, slots=True)
class Function:
    generics: JsonValue = None
    sig: Signature = Signature()
    header: FunctionHeader = FunctionHeader()


@final
@dataclass(frozen=True, slots=True)
class RustdocInner:
    function: Function = Function()
    struct_field: JsonValue = None
    struct: TypeOwner = TypeOwner()
    enum: TypeOwner = TypeOwner()
    union: TypeOwner = TypeOwner()
    trait: TypeOwner = TypeOwner()
    type_alias: TypeAlias = TypeAlias()
    impl: Implementation = Implementation()


@final
@dataclass(frozen=True, slots=True)
class RustdocItem:
    crate_id: int
    inner: RustdocInner
    name: str | None = None
    span: RustdocSpan | None = None


@final
@dataclass(frozen=True, slots=True)
class RustdocPayload:
    index: Mapping[str, RustdocItem]
    paths: Mapping[str, RustdocPath]


@final
@dataclass(frozen=True, slots=True)
class Reference:
    id: str
    path: str


@final
@dataclass(frozen=True, slots=True)
class TraitObject:
    traits: FrozenList[Reference]


@final
@dataclass(frozen=True, slots=True)
class TraitBound:
    trait: Reference


@final
@dataclass(frozen=True, slots=True)
class FunctionPointer:
    pass


type Effect = TraitObject | TraitBound | FunctionPointer


UNKNOWN_TRAIT: Final = "<unknown trait>"


def reference(trait: TraitReference) -> Reference:
    return Reference(str(trait.get("id")), trait.get("path", UNKNOWN_TRAIT))


OBJECT_PAYLOAD: Final[Schema[ObjectPayload]] = Schema("ObjectPayload", "data")
BOUND_PAYLOAD: Final[Schema[BoundPayload]] = Schema("BoundPayload", "data")


def unchecked(node: JsonValue) -> Iterator[Wanted]:
    if isinstance(node, list):
        for value in node:
            yield from unchecked(value)
    if not isinstance(node, dict):
        return
    match node:
        case {"dyn_trait": payload}:
            yield Wanted(OBJECT_PAYLOAD, dumps(payload))
        case {"function_pointer": _}:
            pass
        case fields:
            if "trait_bound" in fields:
                yield Wanted(BOUND_PAYLOAD, dumps(fields.get("trait_bound")))
            for value in fields.values():
                yield from unchecked(value)


def effects(node: JsonValue, *, records: Records) -> Iterator[Effect]:
    if isinstance(node, list):
        for value in node:
            yield from effects(value, records=records)
    if not isinstance(node, dict):
        return
    match node:
        case {"dyn_trait": payload}:
            traits = accepted(
                records, schema=OBJECT_PAYLOAD, source=dumps(payload)
            ).get("traits")
            yield TraitObject(
                FrozenList(reference(bound.get("trait")) for bound in traits)
            )
        case {"function_pointer": _}:
            yield FunctionPointer()
        case fields:
            if "trait_bound" in fields:
                bound = accepted(
                    records,
                    schema=BOUND_PAYLOAD,
                    source=dumps(fields.get("trait_bound")),
                )
                yield TraitBound(reference(bound.get("trait")))
            for value in fields.values():
                yield from effects(value, records=records)


@final
@dataclass(frozen=True, slots=True)
class Item:
    name: str
    path: str
    line: int
    async_function: bool
    effects: FrozenList[Effect]


def item_parts(inner: RustdocInner) -> Iterator[JsonValue]:
    yield inner.function.sig.inputs
    yield inner.function.generics
    yield inner.struct_field
    for owner in (inner.struct, inner.enum, inner.union, inner.trait):
        yield owner.generics
    yield inner.type_alias.generics
    yield inner.type_alias.type
    yield inner.impl.generics
    if inner.impl.trait is not None:
        yield inner.impl.trait.get("args")


def api_item(item: RustdocItem, *, records: Records) -> Item:
    span = item.span or RustdocSpan()
    line = next(iter(span.begin), None)
    return Item(
        item.name or "impl",
        span.filename,
        line if isinstance(line, int) and not isinstance(line, bool) else 0,
        item.inner.function.header.is_async,
        FrozenList(
            effect
            for part in item_parts(item.inner)
            for effect in effects(part, records=records)
        ),
    )


def skipped_impl(implementation: Implementation) -> bool:
    return (
        implementation.is_synthetic or implementation.blanket_impl is not None
    )


def foreign(implementation: Implementation, *, local: Container[str]) -> bool:
    trait = implementation.trait
    return skipped_impl(implementation) or (
        trait is not None and str(trait.get("id")) not in local
    )


def foreign_methods(index: Mapping[str, RustdocItem]) -> FrozenOrderedSet[str]:
    local = FrozenOrderedSet(
        identifier for identifier, item in index.items() if item.crate_id == 0
    )
    return FrozenOrderedSet(
        str(member)
        for identifier, item in index.items()
        if identifier in local and foreign(item.inner.impl, local=local)
        for member in item.inner.impl.items
    )


@final
@dataclass(frozen=True, slots=True)
class Crate:
    items: FrozenList[Item]
    paths: FrozenOrderedDict[str, str]

    def trait_name(self, trait: Reference) -> str:
        return self.paths.get(trait.id) or trait.path


@final
@dataclass(frozen=True, slots=True)
class UnsupportedFormat:
    version: int | None


RUSTDOC_ENVELOPE: Final[Schema[RustdocEnvelope]] = Schema("RustdocEnvelope")
RUSTDOC_PAYLOAD: Final[Schema[RustdocPayload]] = Schema("RustdocPayload")


def crate_wanted(source: str | None, *, records: Records) -> FrozenList[Wanted]:
    if source is None:
        return FrozenList()
    envelope = Wanted(RUSTDOC_ENVELOPE, source)
    version = records.get(envelope)
    if (
        not isinstance(version, RustdocEnvelope)
        or version.format_version not in FORMATS
    ):
        return FrozenList((envelope,))
    payload = Wanted(RUSTDOC_PAYLOAD, source)
    document = records.get(payload)
    index = (
        document.index
        if isinstance(document, RustdocPayload)
        else FrozenOrderedDict[str, RustdocItem]()
    )
    parts = (part for item in index.values() for part in item_parts(item.inner))
    return FrozenList((
        envelope,
        payload,
        *(wanted for part in parts for wanted in unchecked(part)),
    ))


def own_item(item: RustdocItem) -> bool:
    return item.crate_id == 0 and not skipped_impl(item.inner.impl)


def read_crate(
    source: str | None, *, records: Records
) -> Crate | UnsupportedFormat:
    if source is None:
        return UnsupportedFormat(None)
    version = accepted(
        records, schema=RUSTDOC_ENVELOPE, source=source
    ).format_version
    if version not in FORMATS:
        return UnsupportedFormat(version)
    document = accepted(records, schema=RUSTDOC_PAYLOAD, source=source)
    excluded = foreign_methods(document.index)
    return Crate(
        FrozenList(
            api_item(item, records=records)
            for identifier, item in document.index.items()
            if identifier not in excluded and own_item(item)
        ),
        FrozenOrderedDict(
            (
                identifier,
                "::".join(part for part in entry.path if isinstance(part, str)),
            )
            for identifier, entry in document.paths.items()
        ),
    )
