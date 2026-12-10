from typing import Final

import pytest
from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
from standards_runtime.results import Err, Ok
from standards_testkit.declarations import declared_schemas
from standards_testkit.helpers import entry, ok

import checks.base
import checks.plan
import checks.rules.repository
from checks.base.exceptions import EXCEPTION_DOCUMENT
from checks.base.package_json import PACKAGE_MANIFEST
from checks.base.schema import (
    JSON_TABLE,
    JSONC_TABLE,
    Malformed,
    Refusal,
    Wanted,
    accepted,
    all_decoded,
    all_valid,
    allows_untyped,
    decoded,
    recorded,
    refusal_message,
    sought,
    valid,
    valid_entries,
)
from checks.runtime import schemas
from checks.runtime.decoder import decode_json, optional
from checks.runtime.schemas import KINDS, decode
from checks.runtime.schemas import decoded as decoded_records
from tests.texts import known, staged
lazy from checks.base.schema import Records

CORE: Final = (checks.base, checks.plan, checks.rules.repository)
TABLE: Final = '{"a": 1}'
COMMENTED: Final = '{"a": 1} // one'
REFUSED: Final = Malformed(message="Invalid JSON for dict (1 validation error)")


def test_the_core_knows_every_schema_it_declares_but_package_json() -> None:
    declared = declared_schemas(*CORE)
    names = FrozenOrderedSet(schema.name for schema in declared)
    assert sorted(names) == sorted((*KINDS, PACKAGE_MANIFEST.name))
    assert len(declared) == len(KINDS) + 1


def test_a_schema_is_decoded_from_the_form_it_declares() -> None:
    assert decode(
        KINDS, wanted=Wanted(schema=JSON_TABLE, text=TABLE)
    ) == FrozenOrderedDict({"a": 1})
    assert (
        decode(KINDS, wanted=Wanted(schema=JSON_TABLE, text=COMMENTED))
        == REFUSED
    )
    assert decode(
        KINDS, wanted=Wanted(schema=JSONC_TABLE, text=COMMENTED)
    ) == FrozenOrderedDict({"a": 1})
    document = decode(
        KINDS,
        wanted=Wanted(
            schema=EXCEPTION_DOCUMENT, text=entry("a.py", rule="comment")
        ),
    )
    assert document == FrozenOrderedDict({
        "exception": [
            FrozenOrderedDict({
                "path": "a.py",
                "rule": "comment",
                "reason": "r",
            })
        ]
    })
    assert decode(
        KINDS, wanted=Wanted(schema=EXCEPTION_DOCUMENT, text="[[exception]")
    ) == Malformed(message="Invalid TOML at line 1, column 12")


def test_records_keep_what_is_known_and_add_what_is_wanted() -> None:
    first = Wanted(schema=JSON_TABLE, text=TABLE)
    stale: Records = FrozenOrderedDict({
        first: FrozenOrderedDict({"kept": True})
    })
    second = Wanted(schema=JSON_TABLE, text="[1]")
    records = decoded_records(
        KINDS, wanted=FrozenList((first, second)), held=stale
    )
    assert records == FrozenOrderedDict({
        first: FrozenOrderedDict({"kept": True}),
        second: REFUSED,
    })
    assert decoded(
        records, schema=JSON_TABLE, source=TABLE
    ) == FrozenOrderedDict({"kept": True})
    assert known(FrozenList((first,))) == FrozenOrderedDict({
        first: FrozenOrderedDict({"a": 1})
    })


def nested(records: Records) -> FrozenList[Wanted]:
    outer = Wanted(schema=JSON_TABLE, text='{"inner": "{}"}')
    if outer not in records:
        return FrozenList((outer,))
    table = ok(accepted(records, schema=JSON_TABLE, source=outer.text))
    return FrozenList((
        outer,
        Wanted(schema=JSON_TABLE, text=str(table.get("inner"))),
    ))


def test_staging_decodes_until_nothing_new_is_wanted() -> None:
    records = staged(nested)
    assert records == FrozenOrderedDict({
        Wanted(schema=JSON_TABLE, text='{"inner": "{}"}'): FrozenOrderedDict({
            "inner": "{}"
        }),
        Wanted(schema=JSON_TABLE, text="{}"): FrozenOrderedDict(),
    })
    assert schemas.staged(KINDS, want=nested, held=records) == records


def test_a_text_that_was_not_read_is_not_decoded() -> None:
    assert optional(decode_json, text=None, schema=dict[str, int]) is None
    assert optional(
        decode_json, text=TABLE, schema=dict[str, int]
    ) == FrozenOrderedDict({"a": 1})
    assert sought(JSON_TABLE, None, TABLE) == (
        Wanted(schema=JSON_TABLE, text=TABLE),
    )
    records = known(sought(JSON_TABLE, TABLE))
    assert recorded(records, schema=JSON_TABLE, source=None) is None
    assert recorded(
        records, schema=JSON_TABLE, source=TABLE
    ) == FrozenOrderedDict({"a": 1})


def test_a_record_the_shell_did_not_decode_is_malformed() -> None:
    assert decoded(
        FrozenOrderedDict(), schema=JSON_TABLE, source=TABLE
    ) == Malformed(message="dict[str, JsonValue] was not staged")


def test_a_malformed_record_is_refused_where_the_core_needs_it() -> None:
    records = known(sought(JSON_TABLE, COMMENTED, TABLE))
    assert valid(FrozenOrderedDict({"a": 1})) == Ok(
        value=FrozenOrderedDict({"a": 1})
    )
    assert accepted(
        records, schema=JSON_TABLE, source=TABLE, origin="a.json"
    ) == Ok(value=FrozenOrderedDict({"a": 1}))
    assert accepted(records, schema=JSON_TABLE, source=COMMENTED) == Err(
        error=REFUSED
    )
    assert accepted(
        records, schema=JSON_TABLE, source=COMMENTED, origin="a.json"
    ) == Err(error=Malformed(message=f"a.json: {REFUSED.message}"))


def test_every_record_is_valid_or_the_first_refusal_stands() -> None:
    first, second = Malformed(message="first"), Malformed(message="second")
    assert all_valid((Ok(value=1), Ok(value=2))) == Ok(value=(1, 2))
    assert all_valid((Ok(value=1), Err(error=first), Err(error=second))) == (
        Err(error=first)
    )
    assert all_decoded((1, first, second)) == Err(error=first)
    assert all_decoded((1, 2)) == Ok(value=(1, 2))
    assert valid_entries(FrozenOrderedDict({"a": 1, "b": second})) == Err(
        error=second
    )
    assert valid_entries(FrozenOrderedDict({"a": 1})) == Ok(
        value=FrozenOrderedDict({"a": 1})
    )


@pytest.mark.parametrize(
    ("schema", "untyped"),
    FrozenList((
        (FrozenOrderedDict({"type": "any"}), True),
        (FrozenOrderedDict({"type": "int"}), False),
        (
            FrozenOrderedDict({
                "type": "typed-dict",
                "extra_behavior": "allow",
            }),
            True,
        ),
        (
            FrozenOrderedDict({
                "extra_behavior": "allow",
                "extras_schema": FrozenOrderedDict({"type": "int"}),
            }),
            False,
        ),
        (FrozenOrderedDict({"extra_behavior": "forbid"}), False),
        (
            FrozenOrderedDict({
                "type": "list",
                "items_schema": FrozenOrderedDict({"type": "any"}),
            }),
            True,
        ),
        (
            FrozenOrderedDict({
                "type": "union",
                "choices": FrozenList((FrozenOrderedDict({"type": "int"}),)),
            }),
            False,
        ),
        (
            FrozenOrderedDict({
                "type": "union",
                "choices": FrozenList((
                    FrozenOrderedDict({"type": "int"}),
                    FrozenOrderedDict({"type": "any"}),
                )),
            }),
            True,
        ),
        (FrozenList((FrozenOrderedDict({"type": "any"}),)), True),
        (FrozenList((FrozenOrderedDict({"type": "int"}),)), False),
        ("any", False),
    )),
)
def test_a_schema_allows_untyped_values_anywhere_it_nests_them(
    schema: object, *, untyped: bool
) -> None:
    assert allows_untyped(schema) is untyped


def test_a_refusal_names_the_declared_fields_it_failed_and_counts_errors() -> (
    None
):
    fields = FrozenOrderedDict({"a": int, "b": int})
    locations = (("a", 0), ("b",), ("a",), ("c",), (0,), "a")
    assert refusal_message(
        Refusal(origin="JSON", name="T", count=2),
        fields=fields,
        locations=locations,
    ) == ("Invalid JSON for T in a, b (2 validation errors)")
    assert refusal_message(
        Refusal(origin="data", name="T", count=1),
        fields=None,
        locations=locations,
    ) == ("Invalid data for T (1 validation error)")


def malformed() -> int | Malformed:
    return Malformed(message="bad")


def test_a_malformed_record_is_refused_with_no_origin_by_default() -> None:
    assert valid(malformed()) == Err(error=Malformed(message="bad"))


def test_a_record_decoded_as_null_is_known() -> None:
    records: Records = FrozenOrderedDict({
        Wanted(schema=JSON_TABLE, text="null"): None
    })
    assert decoded(records, schema=JSON_TABLE, source="null") is None
