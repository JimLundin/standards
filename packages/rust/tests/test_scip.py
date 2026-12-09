from typing import Final

import pytest
from checks.base.schema import InvalidInputError
from ordered.types import FrozenList

from standards_rust.rules.scip import (
    Descriptor,
    Document,
    Implementation,
    Occurrence,
    base,
    index,
    symbol,
)


def varint(value: int) -> bytes:
    found = bytearray()
    while value >= 0x80:
        found.append((value & 0x7F) | 0x80)
        value >>= 7
    found.append(value)
    return bytes(found)


def tagged(number: int, wire: int) -> bytes:
    return varint(number << 3 | wire)


def sized(number: int, payload: bytes) -> bytes:
    return tagged(number, 2) + varint(len(payload)) + payload


def number(field: int, value: int) -> bytes:
    return tagged(field, 0) + varint(value)


def occurrence(line: int, column: int, name: str, roles: int = 0) -> bytes:
    span = b"".join(map(varint, (line, column, column + 1)))
    return sized(1, span) + sized(2, name.encode()) + number(3, roles)


def document(path: str, *occurrences: bytes) -> bytes:
    return sized(1, path.encode()) + b"".join(
        sized(2, found) for found in occurrences
    )


def test_index_reads_each_document_and_its_occurrences() -> None:
    data = (
        sized(1, b"metadata")
        + sized(2, document("a/src/lib.rs", occurrence(3, 7, "s", 1)))
        + sized(2, document("b/src/lib.rs", occurrence(30, 2, "t", 2)))
    )
    assert index(data) == (
        Document("a/src/lib.rs", FrozenList((Occurrence(3, 7, "s", 1),))),
        Document("b/src/lib.rs", FrozenList((Occurrence(30, 2, "t", 2),))),
    )
    first, second = (found.occurrences for found in index(data))
    assert [(found.defines, found.imports) for found in (*first, *second)] == [
        (True, False),
        (False, True),
    ]


FIXED: Final = tagged(9, 1) + b"\xff" * 8 + tagged(9, 5) + b"\xff" * 4


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (
            sized(
                2,
                document(
                    "x.rs",
                    number(1, 500) + number(1, 9) + sized(2, b"s") + FIXED,
                ),
            )
            + FIXED,
            Document("x.rs", FrozenList((Occurrence(500, 9, "s", 0),))),
        ),
        (
            sized(1, b"metadata") + sized(2, sized(2, b"")),
            Document("", FrozenList((Occurrence(0, 0, "", 0),))),
        ),
    ],
)
def test_index_reads_unpacked_ranges_skips_fixed_fields_and_fills_gaps(
    data: bytes, expected: Document
) -> None:
    assert index(data) == (expected,)


@pytest.mark.parametrize(
    ("data", "problem"),
    [
        (b"\x80", "ends inside a varint"),
        (sized(2, b"abc")[:-1], "ends inside a field"),
        (tagged(2, 3), "has an unknown wire type 3"),
    ],
)
def test_index_refuses_a_malformed_file(data: bytes, problem: str) -> None:
    with pytest.raises(InvalidInputError, match=problem):
        _ = index(data)


def test_symbol_reads_the_package_and_descriptors() -> None:
    found = symbol("rust-analyzer cargo types 0.1.0 lib/`a b`/XmlNode#get().")
    assert found is not None
    assert (found.package, found.name, found.owner) == (
        "types",
        "get",
        "XmlNode",
    )
    assert found.path == (
        Descriptor("lib", "/"),
        Descriptor("a b", "/"),
        Descriptor("XmlNode", "#"),
        Descriptor("get", "()"),
    )
    assert found.implementation is None


@pytest.mark.parametrize(
    ("text", "name", "implementation"),
    [
        (
            "lib/impl#[XmlNode][Speak]speak().",
            "speak",
            Implementation("XmlNode", "Speak"),
        ),
        ("lib/impl#[G1]get(+1).", "get", Implementation("G1", "")),
        (
            "lib/impl#[`Bounded<u8, MIN, MAX>`]get().",
            "get",
            Implementation("Bounded<u8, MIN, MAX>", ""),
        ),
        (
            "lib/ops/impl#[u8][`Add<Self>`]add().",
            "add",
            Implementation("u8", "Add<Self>"),
        ),
        ("lib/impl#", "impl", Implementation("", "")),
    ],
)
def test_symbol_reads_an_implementation(
    text: str, name: str, implementation: Implementation
) -> None:
    found = symbol(f"rust-analyzer cargo a 0.1.0 {text}")
    assert found is not None
    assert (found.name, found.implementation) == (name, implementation)


@pytest.mark.parametrize("text", ["local 4", "rust-analyzer cargo a"])
def test_symbol_skips_local_and_short_symbols(text: str) -> None:
    assert symbol(text) is None


def test_symbol_reads_variants_macros_and_top_level_names() -> None:
    variant = symbol("rust-analyzer cargo a 0.1.0 lib/Mode#On#")
    macro = symbol("rust-analyzer cargo a 0.1.0 lib/getter!")
    root = symbol("rust-analyzer cargo a 0.1.0 lib/")
    assert variant is not None
    assert macro is not None
    assert root is not None
    assert (variant.name, variant.owner) == ("On", "Mode")
    assert (macro.name, macro.last.suffix) == ("getter", "!")
    assert (root.name, root.owner) == ("lib", "")


@pytest.mark.parametrize(
    ("name", "expected"),
    [("crate::Bounded<u8>", "Bounded"), ("Speak", "Speak"), ("", "")],
)
def test_base_drops_the_path_and_arguments(name: str, expected: str) -> None:
    assert base(name) == expected
