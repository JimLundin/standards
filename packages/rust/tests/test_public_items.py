from json import dumps
lazy from collections.abc import Mapping, Sequence

import pytest
from checks.base.schema import Records, Wanted
from checks.runtime.decoder import decode_json
from standards_runtime.collections import FrozenList, FrozenOrderedDict

from standards_rust.rules.public_items import (
    PublicDocument,
    PublicItem,
    UnreadDocument,
    public_items,
    read_public,
)
from standards_rust.rules.rustdoc import RUSTDOC_ENVELOPE, RustdocEnvelope


def entry(
    kind: str, details: object, name: str | None = None, **extra: object
) -> Mapping[str, object]:
    return {
        "crate_id": 0,
        "name": name,
        "span": {"filename": "src/lib.rs", "begin": [3, 1], "end": [5, 2]},
        "visibility": "public",
        "inner": {kind: details},
        **extra,
    }


def listed(index: Mapping[str, object]) -> Sequence[PublicItem]:
    document = decode_json(dumps({"index": {**index}}), schema=PublicDocument)
    assert isinstance(document, PublicDocument)
    return FrozenList(public_items(document.index))


@pytest.mark.parametrize(
    "span",
    [
        None,
        {"filename": "/rustc/src/lib.rs", "begin": [3, 1]},
        {"filename": "src/lib.rs", "begin": []},
    ],
)
def test_an_item_outside_the_crate_s_files_is_not_listed(span: object) -> None:
    assert listed({"1": entry("function", {}, "f", span=span)}) == ()


def test_an_item_names_its_file_and_lines() -> None:
    assert listed({"1": entry("function", {})}) == (
        PublicItem(name="", path="src/lib.rs", begin=3, end=5),
    )


def test_members_are_listed_under_their_owner() -> None:
    slots = {
        "path": "crate::store::Slots",
        "args": {
            "angle_bracketed": {
                "args": [{"type": {"slice": {"primitive": "u8"}}}]
            }
        },
    }
    index = {
        "1": entry("struct", {"kind": {"plain": {"fields": [2]}}}),
        "2": entry("struct_field", {}, "x"),
        "3": entry(
            "impl",
            {"for": {"resolved_path": slots}, "items": [4]},
            visibility="default",
        ),
        "4": entry("function", {}, "get"),
        "5": entry(
            "impl",
            {"for": {"resolved_path": {"path": "Plain"}}, "items": [6]},
            visibility="default",
        ),
        "6": entry("function", {}, "new"),
        "7": entry("impl", {"for": None}, visibility="default"),
    }
    assert [item.qualified for item in listed(index)] == [
        "",
        "x",
        "Slots<[u8]>::get",
        "Plain::new",
    ]


def test_read_public_names_an_unread_format() -> None:
    records: Records = FrozenOrderedDict({
        Wanted(schema=RUSTDOC_ENVELOPE, text="doc.json"): RustdocEnvelope(
            format_version=1
        )
    })
    assert read_public("doc.json", records=records) == UnreadDocument(version=1)
