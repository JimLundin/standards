lazy from collections.abc import Mapping

lazy from checks.base.decoding import JsonValue


def json_table(value: JsonValue) -> Mapping[str, JsonValue]:
    return value if isinstance(value, dict) else {}
