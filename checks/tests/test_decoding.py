from math import inf

import pytest

from checks.base.decoding import (
    DecodeError,
    decode_json,
    decode_jsonc,
    decode_toml,
)


def test_toml_requires_the_declared_field_type() -> None:
    assert decode_toml("enabled = true", dict[str, bool]) == {"enabled": True}
    with pytest.raises(DecodeError, match="Invalid data for dict"):
        _ = decode_toml('enabled = "true"', dict[str, bool])


def test_toml_syntax_error_reports_location_without_content() -> None:
    with pytest.raises(DecodeError, match="Invalid TOML at line 2") as failure:
        _ = decode_toml(
            "private_value = 1\nprivate_value = 2\n", dict[str, bool]
        )
    assert "private_value" not in str(failure.value)


def test_decoder_requires_a_type_for_nested_values() -> None:
    with pytest.raises(DecodeError, match="untyped values"):
        _ = decode_json('{"entries": ["item"]}', dict[str, object])


@pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity"])
def test_json_and_jsonc_reject_non_json_number_literals(token: str) -> None:
    with pytest.raises(DecodeError, match="Invalid JSON"):
        _ = decode_json(f"[{token}]", list[float])
    with pytest.raises(DecodeError, match="Invalid JSON"):
        _ = decode_jsonc(f"[/* limit */ {token},]", list[float])


def test_json_and_jsonc_keep_non_json_number_literals_inside_strings() -> None:
    source = r'["NaN \"Infinity\"", "-Infinity"]'
    expected = ['NaN "Infinity"', "-Infinity"]
    assert decode_json(source, list[str]) == expected
    assert decode_jsonc(f"/* NaN */{source}", list[str]) == expected


def test_toml_keeps_infinity() -> None:
    assert decode_toml("limit = inf", dict[str, float]) == {"limit": inf}
