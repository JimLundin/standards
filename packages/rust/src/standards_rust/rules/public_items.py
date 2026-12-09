from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, TypedDict, final
lazy from collections.abc import Iterator, Mapping

from checks.base.schema import JsonValue, Records, Schema, Wanted, accepted
from standards_runtime.ordered import FrozenList, FrozenOrderedSet

from standards_rust.rules.rustdoc import (
    FORMATS,
    RUSTDOC_ENVELOPE,
    RustdocEnvelope,
)

type Identifier = int | str


@final
@dataclass(frozen=True, slots=True)
class Member:
    identifier: Identifier
    owner: str
    trait_item: bool = False
    tuple_field: bool = False


@final
@dataclass(frozen=True, slots=True)
class PublicSpan:
    filename: str = "?"
    begin: Sequence[int] = ()
    end: Sequence[int] = ()


@final
@dataclass(frozen=True, slots=True)
class StructInner:
    kind: JsonValue = None
    fields: Sequence[Identifier] = ()


@final
@dataclass(frozen=True, slots=True)
class EnumInner:
    variants: Sequence[Identifier] = ()


@final
@dataclass(frozen=True, slots=True)
class TraitInner:
    items: Sequence[Identifier] = ()


ImplInner: Final = TypedDict(
    "ImplInner", {"for": JsonValue, "items": Sequence[Identifier]}, total=False
)


@final
@dataclass(frozen=True, slots=True)
class PublicInner:
    struct: StructInner | None = None
    union: StructInner | None = None
    enum: EnumInner | None = None
    trait: TraitInner | None = None
    impl: ImplInner | None = None
    function: JsonValue = None
    constant: JsonValue = None
    static: JsonValue = None
    type_alias: JsonValue = None
    macro: JsonValue = None


@final
@dataclass(frozen=True, slots=True)
class PublicEntry:
    crate_id: int
    inner: PublicInner
    name: str | None = None
    span: PublicSpan | None = None
    visibility: JsonValue = None


@final
@dataclass(frozen=True, slots=True)
class PublicDocument:
    index: Mapping[str, PublicEntry]


PUBLIC_DOCUMENT: Final[Schema[PublicDocument]] = Schema("PublicDocument")


@final
@dataclass(frozen=True, slots=True)
class PublicItem:
    name: str
    path: str
    begin: int
    end: int
    owner: str = ""
    trait_item: bool = False
    tuple_field: bool = False

    @property
    def qualified(self) -> str:
        return f"{self.owner}::{self.name}" if self.owner else self.name


def declares(inner: PublicInner) -> bool:
    return any(
        kind is not None
        for kind in (
            inner.function,
            inner.constant,
            inner.static,
            inner.type_alias,
            inner.macro,
            inner.struct,
            inner.union,
            inner.enum,
            inner.trait,
        )
    )


def rendered(node: JsonValue) -> str:
    match node:
        case {"resolved_path": {"path": str(path), **rest}}:
            *_, name = path.split("::")
            return f"{name}{generic_arguments(rest.get('args'))}"
        case {"primitive": str(name)} | {"generic": str(name)}:
            return name
        case {"borrowed_ref": {"type": inner}}:
            return f"&{rendered(inner)}"
        case {"slice": inner}:
            return f"[{rendered(inner)}]"
        case _:
            return "?"


def generic_arguments(node: JsonValue) -> str:
    match node:
        case {"angle_bracketed": {"args": [_, *_] as arguments}}:
            return f"<{', '.join(map(generic_argument, arguments))}>"
        case _:
            return ""


def generic_argument(node: JsonValue) -> str:
    match node:
        case {"type": inner}:
            return rendered(inner)
        case {"const": {"expr": str(expression)}}:
            return expression
        case {"lifetime": str(lifetime)}:
            return lifetime
        case _:
            return "?"


def located(entry: PublicEntry) -> PublicSpan | None:
    span = entry.span
    if span is None or span.filename.startswith("/") or not span.begin:
        return None
    return span


def item_of(
    entry: PublicEntry,
    *,
    owner: str = "",
    trait_item: bool = False,
    tuple_field: bool = False,
) -> PublicItem | None:
    span = located(entry)
    if span is None:
        return None
    begin, *_ = span.begin
    end, *_ = (*span.end, begin)
    return PublicItem(
        entry.name or "",
        span.filename,
        begin,
        end,
        owner,
        trait_item,
        tuple_field,
    )


def field_ids(inner: StructInner) -> tuple[FrozenList[Identifier], bool]:
    match inner.kind:
        case {"plain": {"fields": list(found)}}:
            return FrozenList(
                field for field in found if isinstance(field, int | str)
            ), False
        case {"tuple": list(found)}:
            return FrozenList(
                field for field in found if isinstance(field, int | str)
            ), True
        case _:
            return FrozenList(inner.fields), False


def field_members(
    index: Mapping[str, PublicEntry], *, name: str, owned: StructInner
) -> Iterator[Member]:
    found, tuple_field = field_ids(owned)
    for field in found:
        entry = index.get(str(field))
        if entry is not None and entry.visibility == "public":
            yield Member(field, name, tuple_field=tuple_field)


def members(
    index: Mapping[str, PublicEntry], *, name: str, inner: PublicInner
) -> Iterator[Member]:
    for owned in (inner.struct, inner.union):
        if owned is not None:
            yield from field_members(index, name=name, owned=owned)
    variants = inner.enum.variants if inner.enum is not None else ()
    yield from (Member(variant, name) for variant in variants)
    items = inner.trait.items if inner.trait is not None else ()
    yield from (Member(member, name, trait_item=True) for member in items)


def impl_members(
    index: Mapping[str, PublicEntry], *, implementation: ImplInner
) -> Iterator[Member]:
    owner = rendered(implementation.get("for"))
    for member in implementation.get("items", ()):
        entry = index.get(str(member))
        if entry is not None and entry.visibility == "public":
            yield Member(member, owner)


def owned_items(index: Mapping[str, PublicEntry]) -> Iterator[Member]:
    for entry in index.values():
        if entry.crate_id != 0:
            continue
        inner = entry.inner
        if inner.impl is not None:
            yield from impl_members(index, implementation=inner.impl)
        elif entry.visibility == "public":
            yield from members(index, name=entry.name or "", inner=inner)


def exported(entry: PublicEntry) -> bool:
    public = entry.crate_id == 0 and entry.visibility == "public"
    return public and declares(entry.inner)


def public_items(index: Mapping[str, PublicEntry]) -> FrozenList[PublicItem]:
    owned = FrozenList(owned_items(index))
    nested = FrozenOrderedSet(str(member.identifier) for member in owned)
    top = (
        item_of(entry)
        for identifier, entry in index.items()
        if identifier not in nested and exported(entry)
    )
    inner = (
        item_of(
            entry,
            owner=member.owner,
            trait_item=member.trait_item,
            tuple_field=member.tuple_field,
        )
        for member in owned
        if (entry := index.get(str(member.identifier))) is not None
    )
    return FrozenList(
        FrozenOrderedSet(item for item in (*top, *inner) if item is not None)
    )


@final
@dataclass(frozen=True, slots=True)
class UnreadDocument:
    version: int | None


def public_wanted(
    sources: Sequence[str | None], *, records: Records
) -> FrozenList[Wanted]:
    return FrozenList(
        wanted
        for source in sources
        for wanted in source_wanted(source, records=records)
    )


def source_wanted(
    source: str | None, *, records: Records
) -> FrozenList[Wanted]:
    if source is None:
        return FrozenList()
    envelope = Wanted(RUSTDOC_ENVELOPE, source)
    version = records.get(envelope)
    if (
        not isinstance(version, RustdocEnvelope)
        or version.format_version not in FORMATS
    ):
        return FrozenList((envelope,))
    return FrozenList((envelope, Wanted(PUBLIC_DOCUMENT, source)))


def read_public(
    source: str | None, *, records: Records
) -> FrozenList[PublicItem] | UnreadDocument:
    if source is None:
        return UnreadDocument(None)
    version = accepted(
        records, schema=RUSTDOC_ENVELOPE, source=source
    ).format_version
    if version not in FORMATS:
        return UnreadDocument(version)
    return public_items(
        accepted(records, schema=PUBLIC_DOCUMENT, source=source).index
    )
