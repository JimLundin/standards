from collections.abc import Sequence
from dataclasses import dataclass
from typing import TypedDict
lazy from collections.abc import Iterator, Mapping

from checks.base.schema import JsonValue, Records, Schema, Wanted, accepted
from ordered.types import FrozenList, FrozenOrderedSet

from standards_rust.rules.rustdoc import (
    FORMATS,
    RUSTDOC_ENVELOPE,
    RustdocEnvelope,
)

type Identifier = int | str
type Member = tuple[Identifier, str, bool, bool]


@dataclass(frozen=True, slots=True)
class PublicSpan:
    filename: str = "?"
    begin: Sequence[int] = ()
    end: Sequence[int] = ()


@dataclass(frozen=True, slots=True)
class StructInner:
    kind: JsonValue = None
    fields: Sequence[Identifier] = ()


@dataclass(frozen=True, slots=True)
class EnumInner:
    variants: Sequence[Identifier] = ()


@dataclass(frozen=True, slots=True)
class TraitInner:
    items: Sequence[Identifier] = ()


ImplInner = TypedDict(
    "ImplInner",
    {
        "for": JsonValue,
        "trait": JsonValue,
        "items": Sequence[Identifier],
        "is_synthetic": bool,
        "blanket_impl": JsonValue,
    },
    total=False,
)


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


@dataclass(frozen=True, slots=True)
class PublicEntry:
    crate_id: int
    inner: PublicInner
    name: str | None = None
    span: PublicSpan | None = None
    visibility: JsonValue = None


@dataclass(frozen=True, slots=True)
class PublicDocument:
    index: Mapping[str, PublicEntry]


PUBLIC_DOCUMENT: Schema[PublicDocument] = Schema("PublicDocument")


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
            *_, name = path.rsplit("::", 1)
            arguments = FrozenList(generic_arguments(rest.get("args")))
            return f"{name}<{', '.join(arguments)}>" if arguments else name
        case {"primitive": str(name)} | {"generic": str(name)}:
            return name
        case {"borrowed_ref": {"type": inner}}:
            return f"&{rendered(inner)}"
        case {"slice": inner}:
            return f"[{rendered(inner)}]"
        case _:
            return "?"


def generic_arguments(node: JsonValue) -> Iterator[str]:
    match node:
        case {"angle_bracketed": {"args": list(arguments)}}:
            for argument in arguments:
                match argument:
                    case {"type": inner}:
                        yield rendered(inner)
                    case {"const": {"expr": str(expression)}}:
                        yield expression
                    case {"lifetime": str(lifetime)}:
                        yield lifetime
                    case _:
                        yield "?"
        case _:
            return


def located(entry: PublicEntry) -> PublicSpan | None:
    span = entry.span
    if span is None or span.filename.startswith("/") or not span.begin:
        return None
    return span


def item_of(
    entry: PublicEntry,
    owner: str = "",
    *,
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
    index: Mapping[str, PublicEntry], name: str, owned: StructInner
) -> Iterator[Member]:
    found, tuple_field = field_ids(owned)
    for field in found:
        entry = index.get(str(field))
        if entry is not None and entry.visibility == "public":
            yield field, name, False, tuple_field


def members(
    index: Mapping[str, PublicEntry], name: str, inner: PublicInner
) -> Iterator[Member]:
    for owned in (inner.struct, inner.union):
        if owned is not None:
            yield from field_members(index, name, owned)
    variants = inner.enum.variants if inner.enum is not None else ()
    yield from ((variant, name, False, False) for variant in variants)
    items = inner.trait.items if inner.trait is not None else ()
    yield from ((member, name, True, False) for member in items)


def inherent(implementation: ImplInner) -> bool:
    return (
        implementation.get("trait") is None
        and not implementation.get("is_synthetic", False)
        and implementation.get("blanket_impl") is None
    )


def impl_members(
    index: Mapping[str, PublicEntry], implementation: ImplInner
) -> Iterator[Member]:
    if not inherent(implementation):
        return
    owner = rendered(implementation.get("for"))
    for member in implementation.get("items", ()):
        entry = index.get(str(member))
        if entry is not None and entry.visibility == "public":
            yield member, owner, False, False


def owned_items(index: Mapping[str, PublicEntry]) -> Iterator[Member]:
    for entry in index.values():
        if entry.crate_id != 0:
            continue
        inner = entry.inner
        if inner.impl is not None:
            yield from impl_members(index, inner.impl)
        elif entry.visibility == "public":
            yield from members(index, entry.name or "", inner)


def impl_owned(index: Mapping[str, PublicEntry]) -> FrozenOrderedSet[str]:
    return FrozenOrderedSet(
        str(member)
        for entry in index.values()
        if entry.inner.impl is not None
        for member in entry.inner.impl.get("items", ())
    )


def public_items(index: Mapping[str, PublicEntry]) -> FrozenList[PublicItem]:
    owned = FrozenList(owned_items(index))
    nested = impl_owned(index) | FrozenOrderedSet(
        str(member) for member, *_ in owned
    )
    top = (
        item_of(entry)
        for identifier, entry in index.items()
        if entry.crate_id == 0
        and identifier not in nested
        and entry.visibility == "public"
        and declares(entry.inner)
    )
    inner = (
        item_of(entry, owner, trait_item=trait_item, tuple_field=tuple_field)
        for member, owner, trait_item, tuple_field in owned
        if (entry := index.get(str(member))) is not None
    )
    return FrozenList(
        FrozenOrderedSet(item for item in (*top, *inner) if item is not None)
    )


@dataclass(frozen=True, slots=True)
class UnreadDocument:
    version: int | None


def public_wanted(
    sources: Sequence[str | None], records: Records
) -> FrozenList[Wanted]:
    return FrozenList(
        wanted
        for source in sources
        for wanted in source_wanted(source, records)
    )


def source_wanted(source: str | None, records: Records) -> FrozenList[Wanted]:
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
    source: str | None, records: Records
) -> FrozenList[PublicItem] | UnreadDocument:
    if source is None:
        return UnreadDocument(None)
    version = accepted(records, RUSTDOC_ENVELOPE, source).format_version
    if version not in FORMATS:
        return UnreadDocument(version)
    return public_items(accepted(records, PUBLIC_DOCUMENT, source).index)
