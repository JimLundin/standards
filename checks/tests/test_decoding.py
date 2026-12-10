from math import inf

import pytest
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.results import Err, Ok, Result
from standards_testkit.helpers import ok

from checks.base.schema import EMPTY_MAPPING, Malformed
from checks.runtime.decoder import (
    decode_data,
    decode_env,
    decode_json,
    decode_jsonc,
    decode_toml,
    decode_yaml,
    validate,
)


def message(record: Result[object, Malformed]) -> str:
    assert isinstance(record, Err)
    return record.error.message


def test_toml_requires_the_declared_field_type() -> None:
    assert decode_toml("enabled = true", schema=dict[str, bool]) == Ok(
        value=FrozenOrderedDict({"enabled": True})
    )
    assert message(decode_toml('enabled = "true"', schema=dict[str, bool])) == (
        "Invalid data for dict (1 validation error)"
    )


def test_toml_syntax_error_reports_location_without_content() -> None:
    found = message(
        decode_toml(
            "private_value = 1\nprivate_value = 2\n", schema=dict[str, bool]
        )
    )
    assert found.startswith("Invalid TOML at line 2")
    assert "private_value" not in found


def test_decoder_requires_a_type_for_nested_values() -> None:
    assert "untyped values" in message(
        decode_json('{"entries": ["item"]}', schema=dict[str, object])
    )
    assert "untyped values" in message(
        validate(EMPTY_MAPPING, schema=dict[str, object])
    )


@pytest.mark.parametrize("token", FrozenList(("NaN", "Infinity", "-Infinity")))
def test_json_and_jsonc_reject_non_json_number_literals(token: str) -> None:
    assert message(decode_json(f"[{token}]", schema=list[float])).startswith(
        "Invalid JSON"
    )
    assert message(
        decode_jsonc(f"[/* limit */ {token},]", schema=list[float])
    ).startswith("Invalid JSON")


def test_json_and_jsonc_keep_non_json_number_literals_inside_strings() -> None:
    source = r'["NaN \"Infinity\"", "-Infinity"]'
    assert ok(decode_json(source, schema=list[str])) == [
        'NaN "Infinity"',
        "-Infinity",
    ]
    assert ok(decode_jsonc(f"/* NaN */{source}", schema=list[str])) == [
        'NaN "Infinity"',
        "-Infinity",
    ]


def test_toml_keeps_infinity() -> None:
    assert decode_toml("limit = inf", schema=dict[str, float]) == Ok(
        value=FrozenOrderedDict({"limit": inf})
    )


def test_yaml_decodes_into_the_declared_type_or_reports_no_content() -> None:
    assert decode_yaml("id: rule\n", schema=dict[str, str]) == Ok(
        value=FrozenOrderedDict({"id": "rule"})
    )
    assert message(decode_yaml("id: [private\n", schema=dict[str, str])) == (
        "Invalid YAML"
    )
    assert message(decode_yaml("id: 1\n", schema=dict[str, str])) == (
        "Invalid data for dict (1 validation error)"
    )


def test_yaml_reads_only_core_schema_words_as_booleans() -> None:
    assert decode_yaml(
        "answer: yes\nswitch: on\nflag: true\nnone: False\n",
        schema=dict[str, str | bool],
    ) == Ok(
        value=FrozenOrderedDict({
            "answer": "yes",
            "switch": "on",
            "flag": True,
            "none": False,
        })
    )


def test_data_validates_a_json_value_as_parsed_data() -> None:
    assert decode_data('{"a": 1}', schema=dict[str, int]) == Ok(
        value=FrozenOrderedDict({"a": 1})
    )
    assert message(decode_data('{"a": "1"}', schema=dict[str, int])) == (
        "Invalid data for dict (1 validation error)"
    )
    assert message(decode_data("{", schema=dict[str, int])) == "Invalid JSON"


def test_an_env_file_decodes_its_name_and_value_lines() -> None:
    text = "# NODE=1\nNODE=26.13.1\nlower=1\nUV=0.13.8\n"
    assert decode_env(text, schema=dict[str, str]) == Ok(
        value=FrozenOrderedDict({"NODE": "26.13.1", "UV": "0.13.8"})
    )


def test_an_env_file_refusal_names_the_env_file() -> None:
    assert message(decode_env("UV=1\n", schema=dict[str, int])) == (
        "Invalid env file for dict (1 validation error)"
    )
