lazy from collections.abc import Mapping, Sequence

lazy from checks.core.decoding import JsonValue, TomlValue


def json_table(value: JsonValue) -> Mapping[str, JsonValue]:
    return value if isinstance(value, dict) else {}


def toml_table(value: TomlValue | None) -> Mapping[str, TomlValue]:
    return value if isinstance(value, dict) else {}


def toml_entries(value: TomlValue | None) -> Sequence[TomlValue]:
    return value if isinstance(value, list) else ()
