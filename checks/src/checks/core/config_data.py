lazy from collections.abc import Mapping, Sequence

from checks.core.decoding import JsonValue, TomlValue, decode_toml


def toml_config[T](source: str | None, schema: type[T], empty: T) -> T:
    return empty if source is None else decode_toml(source, schema)


def json_table(value: JsonValue) -> Mapping[str, JsonValue]:
    return value if isinstance(value, dict) else {}


def toml_table(value: TomlValue | None) -> Mapping[str, TomlValue]:
    return value if isinstance(value, dict) else {}


def toml_entries(value: TomlValue | None) -> Sequence[TomlValue]:
    return value if isinstance(value, list) else ()
