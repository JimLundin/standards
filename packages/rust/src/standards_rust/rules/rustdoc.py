from json import dumps
from typing import Final, TypedDict, final
lazy from collections.abc import Container, Iterator, Mapping, Sequence

from checks.base.schema import (
    JsonValue,
    Malformed,
    Records,
    Schema,
    Wanted,
    decoded,
)
from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
from standards_runtime.records import record
from standards_runtime.results import Err, Ok, Result, collected

FORMATS: Final = FrozenOrderedSet((61,))


@final
@record
class RustdocEnvelope:
    format_version: int | None = None


@final
@record
class RustdocSpan:
    filename: str = "?"
    begin: Sequence[JsonValue] = ()


@final
@record
class RustdocPath:
    path: Sequence[JsonValue] = ()


@final
@record
class TypeOwner:
    generics: JsonValue = None


@final
@record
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
@record
class Implementation:
    generics: JsonValue = None
    trait: TraitReference | None = None
    items: Sequence[int | str] = ()
    is_synthetic: bool = False
    blanket_impl: JsonValue = None


@final
@record
class Signature:
    inputs: JsonValue = None


@final
@record
class FunctionHeader:
    is_async: bool = False


@final
@record
class Function:
    generics: JsonValue = None
    sig: Signature = Signature()
    header: FunctionHeader = FunctionHeader()


@final
@record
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
@record
class RustdocItem:
    crate_id: int
    inner: RustdocInner
    name: str | None = None
    span: RustdocSpan | None = None


@final
@record
class RustdocPayload:
    index: Mapping[str, RustdocItem]
    paths: Mapping[str, RustdocPath]


@final
@record
class Reference:
    id: str
    path: str


@final
@record
class TraitObject:
    traits: FrozenList[Reference]


@final
@record
class TraitBound:
    trait: Reference


@final
@record
class FunctionPointer:
    pass


type Effect = TraitObject | TraitBound | FunctionPointer


UNKNOWN_TRAIT: Final = "<unknown trait>"


def reference(trait: TraitReference) -> Reference:
    return Reference(
        id=str(trait.get("id")), path=trait.get("path", UNKNOWN_TRAIT)
    )


OBJECT_PAYLOAD: Final[Schema[ObjectPayload]] = Schema(
    name="ObjectPayload", form="data"
)
BOUND_PAYLOAD: Final[Schema[BoundPayload]] = Schema(
    name="BoundPayload", form="data"
)


def unchecked(node: JsonValue) -> Iterator[Wanted]:
    if isinstance(node, list | tuple):
        for value in node:
            yield from unchecked(value)
    if not isinstance(node, Mapping):
        return
    match node:
        case {"dyn_trait": payload}:
            yield Wanted(
                schema=OBJECT_PAYLOAD, text=dumps(payload, default=dict)
            )
        case {"function_pointer": _}:
            pass
        case fields:
            if "trait_bound" in fields:
                yield Wanted(
                    schema=BOUND_PAYLOAD,
                    text=dumps(fields.get("trait_bound"), default=dict),
                )
            for value in fields.values():
                yield from unchecked(value)


def effects(
    node: JsonValue, *, records: Records
) -> Iterator[Result[Effect, Malformed]]:
    if isinstance(node, list | tuple):
        for value in node:
            yield from effects(value, records=records)
    if not isinstance(node, Mapping):
        return
    match node:
        case {"dyn_trait": payload}:
            found = decoded(
                records,
                schema=OBJECT_PAYLOAD,
                source=dumps(payload, default=dict),
            )
            if isinstance(found, Err):
                yield found
                return
            yield Ok(
                value=TraitObject(
                    traits=FrozenList(
                        reference(bound.get("trait"))
                        for bound in found.value.get("traits")
                    )
                )
            )
        case {"function_pointer": _}:
            yield Ok(value=FunctionPointer())
        case fields:
            if "trait_bound" in fields:
                bound = decoded(
                    records,
                    schema=BOUND_PAYLOAD,
                    source=dumps(fields.get("trait_bound"), default=dict),
                )
                if isinstance(bound, Err):
                    yield bound
                    return
                yield Ok(
                    value=TraitBound(trait=reference(bound.value.get("trait")))
                )
            for value in fields.values():
                yield from effects(value, records=records)


@final
@record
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


def api_item(item: RustdocItem, *, records: Records) -> Result[Item, Malformed]:
    found = collected(
        effect
        for part in item_parts(item.inner)
        for effect in effects(part, records=records)
    )
    if isinstance(found, Err):
        return found
    span = item.span or RustdocSpan()
    line = next(iter(span.begin), None)
    return Ok(
        value=Item(
            name=item.name or "impl",
            path=span.filename,
            line=line
            if isinstance(line, int) and not isinstance(line, bool)
            else 0,
            async_function=item.inner.function.header.is_async,
            effects=found.value,
        )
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
@record
class Crate:
    items: FrozenList[Item]
    paths: FrozenOrderedDict[str, str]

    def trait_name(self, trait: Reference) -> str:
        return self.paths.get(trait.id) or trait.path


@final
@record
class UnsupportedFormat:
    version: int | None


RUSTDOC_ENVELOPE: Final[Schema[RustdocEnvelope]] = Schema(
    name="RustdocEnvelope"
)
RUSTDOC_PAYLOAD: Final[Schema[RustdocPayload]] = Schema(name="RustdocPayload")


def crate_wanted(source: str | None, *, records: Records) -> FrozenList[Wanted]:
    if source is None:
        return FrozenList()
    envelope = Wanted(schema=RUSTDOC_ENVELOPE, text=source)
    version = decoded(records, schema=RUSTDOC_ENVELOPE, source=source)
    if (
        not isinstance(version, Ok)
        or version.value.format_version not in FORMATS
    ):
        return FrozenList((envelope,))
    payload = Wanted(schema=RUSTDOC_PAYLOAD, text=source)
    document = decoded(records, schema=RUSTDOC_PAYLOAD, source=source)
    index = (
        document.value.index
        if isinstance(document, Ok)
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
) -> Result[Crate | UnsupportedFormat, Malformed]:
    if source is None:
        return Ok(value=UnsupportedFormat(version=None))
    envelope = decoded(records, schema=RUSTDOC_ENVELOPE, source=source)
    if isinstance(envelope, Err):
        return envelope
    version = envelope.value.format_version
    if version not in FORMATS:
        return Ok(value=UnsupportedFormat(version=version))
    document = decoded(records, schema=RUSTDOC_PAYLOAD, source=source)
    if isinstance(document, Err):
        return document
    excluded = foreign_methods(document.value.index)
    items = collected(
        api_item(item, records=records)
        for identifier, item in document.value.index.items()
        if identifier not in excluded and own_item(item)
    )
    if isinstance(items, Err):
        return items
    return Ok(
        value=Crate(
            items=items.value,
            paths=FrozenOrderedDict(
                (
                    identifier,
                    "::".join(
                        part for part in entry.path if isinstance(part, str)
                    ),
                )
                for identifier, entry in document.value.paths.items()
            ),
        )
    )
