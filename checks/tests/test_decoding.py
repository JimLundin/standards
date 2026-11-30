import pytest

from checks.core.decoding import DecodeError, decode_json, decode_toml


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
