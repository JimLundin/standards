import pkgutil
from importlib import import_module
lazy from collections.abc import Mapping

import pytest
import standards_python.rules
import standards_rust.rules
import standards_typescript.rules
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet
from standards_testkit.helpers import entry

import checks.base
import checks.plan
import checks.rules.repository
from checks.base.exceptions import EXCEPTION_DOCUMENT
from checks.base.schema import (
    JSON_TABLE,
    JSONC_TABLE,
    InvalidInputError,
    Malformed,
    Refusal,
    Schema,
    Wanted,
    accepted,
    allows_untyped,
    decoded,
    recorded,
    refusal_message,
    sought,
    valid,
)
from checks.runtime import schemas
from checks.runtime.decoder import decode_json, optional
from checks.runtime.schemas import KINDS, decode
from checks.runtime.schemas import decoded as decoded_records
from tests.texts import KINDS as ALL_KINDS
from tests.texts import known, staged
lazy from checks.base.schema import Records

CORE = (
    checks.base,
    checks.plan,
    standards_python.rules,
    checks.rules.repository,
    standards_rust.rules,
    standards_typescript.rules,
)
TABLE = '{"a": 1}'
COMMENTED = '{"a": 1} // one'
REFUSED = Malformed("Invalid JSON for dict (1 validation error)")


def members(module: str) -> FrozenList[object]:
    found: Mapping[str, object] = vars(import_module(module))
    return FrozenList(found.values())


def declared_schemas() -> FrozenOrderedSet[Schema[object]]:
    return FrozenOrderedSet(
        value
        for package in CORE
        for module in pkgutil.iter_modules(package.__path__)
        for value in members(f"{package.__name__}.{module.name}")
        if isinstance(value, Schema)
    )


def test_the_core_and_the_language_packages_know_every_schema_declared() -> (
    None
):
    declared = declared_schemas()
    names = FrozenOrderedSet(schema.name for schema in declared)
    assert sorted(names) == sorted(ALL_KINDS)
    assert len(declared) == len(ALL_KINDS)


def test_a_schema_is_decoded_from_the_form_it_declares() -> None:
    assert decode(KINDS, Wanted(JSON_TABLE, TABLE)) == {"a": 1}
    assert decode(KINDS, Wanted(JSON_TABLE, COMMENTED)) == REFUSED
    assert decode(KINDS, Wanted(JSONC_TABLE, COMMENTED)) == {"a": 1}
    document = decode(
        KINDS, Wanted(EXCEPTION_DOCUMENT, entry("a.py", "comment"))
    )
    assert document == {
        "exception": [{"path": "a.py", "rule": "comment", "reason": "r"}]
    }
    assert decode(
        KINDS, Wanted(EXCEPTION_DOCUMENT, "[[exception]")
    ) == Malformed("Invalid TOML at line 1, column 12")


def test_records_keep_what_is_known_and_add_what_is_wanted() -> None:
    first = Wanted(JSON_TABLE, TABLE)
    stale: Records = FrozenOrderedDict({first: {"kept": True}})
    second = Wanted(JSON_TABLE, "[1]")
    records = decoded_records(KINDS, FrozenList((first, second)), stale)
    assert records == {first: {"kept": True}, second: REFUSED}
    assert decoded(records, JSON_TABLE, TABLE) == {"kept": True}
    assert known(FrozenList((first,))) == {first: {"a": 1}}


def nested(records: Records) -> FrozenList[Wanted]:
    outer = Wanted(JSON_TABLE, '{"inner": "{}"}')
    if outer not in records:
        return FrozenList((outer,))
    table = accepted(records, JSON_TABLE, outer.text)
    return FrozenList((outer, Wanted(JSON_TABLE, str(table.get("inner")))))


def test_staging_decodes_until_nothing_new_is_wanted() -> None:
    records = staged(nested)
    assert records == {
        Wanted(JSON_TABLE, '{"inner": "{}"}'): {"inner": "{}"},
        Wanted(JSON_TABLE, "{}"): {},
    }
    assert schemas.staged(KINDS, nested, records) == records


def test_a_text_that_was_not_read_is_not_decoded() -> None:
    assert optional(decode_json, None, dict[str, int]) is None
    assert optional(decode_json, TABLE, dict[str, int]) == {"a": 1}
    assert sought(JSON_TABLE, None, TABLE) == (Wanted(JSON_TABLE, TABLE),)
    records = known(sought(JSON_TABLE, TABLE))
    assert recorded(records, JSON_TABLE, None) is None
    assert recorded(records, JSON_TABLE, TABLE) == {"a": 1}


def test_a_record_the_shell_did_not_decode_is_a_fault_not_a_finding() -> None:
    with pytest.raises(KeyError, match="dict"):
        _ = decoded(FrozenOrderedDict(), JSON_TABLE, TABLE)


def test_a_malformed_record_is_refused_where_the_core_needs_it() -> None:
    records = known(sought(JSON_TABLE, COMMENTED, TABLE))
    assert valid({"a": 1}) == {"a": 1}
    assert accepted(records, JSON_TABLE, TABLE, "a.json") == {"a": 1}
    with pytest.raises(InvalidInputError) as plain:
        _ = accepted(records, JSON_TABLE, COMMENTED)
    assert str(plain.value) == REFUSED.message
    with pytest.raises(InvalidInputError) as named:
        _ = accepted(records, JSON_TABLE, COMMENTED, "a.json")
    assert str(named.value) == f"a.json: {REFUSED.message}"


@pytest.mark.parametrize(
    ("schema", "untyped"),
    [
        ({"type": "any"}, True),
        ({"type": "int"}, False),
        ({"type": "typed-dict", "extra_behavior": "allow"}, True),
        ({"extra_behavior": "allow", "extras_schema": {"type": "int"}}, False),
        ({"extra_behavior": "forbid"}, False),
        ({"type": "list", "items_schema": {"type": "any"}}, True),
        ({"type": "union", "choices": [{"type": "int"}]}, False),
        (
            {"type": "union", "choices": [{"type": "int"}, {"type": "any"}]},
            True,
        ),
        ([{"type": "any"}], True),
        ([{"type": "int"}], False),
        ("any", False),
    ],
)
def test_a_schema_allows_untyped_values_anywhere_it_nests_them(
    schema: object, *, untyped: bool
) -> None:
    assert allows_untyped(schema) is untyped


def test_a_refusal_names_the_declared_fields_it_failed_and_counts_errors() -> (
    None
):
    fields = {"a": int, "b": int}
    locations = (("a", 0), ("b",), ("a",), ("c",), (0,), "a")
    assert refusal_message(Refusal("JSON", "T", 2), fields, locations) == (
        "Invalid JSON for T in a, b (2 validation errors)"
    )
    assert refusal_message(Refusal("data", "T", 1), None, locations) == (
        "Invalid data for T (1 validation error)"
    )


def malformed() -> int | Malformed:
    return Malformed("bad")


def test_a_malformed_record_is_refused_with_no_origin_by_default() -> None:
    with pytest.raises(InvalidInputError) as refused:
        _ = valid(malformed())
    assert str(refused.value) == "bad"


def test_a_record_decoded_as_null_is_known() -> None:
    records: Records = FrozenOrderedDict({Wanted(JSON_TABLE, "null"): None})
    assert decoded(records, JSON_TABLE, "null") is None
