lazy from collections.abc import Mapping

from std.collections import FrozenOrderedDict
lazy from std.schema import JsonValue


def json_table(value: JsonValue) -> Mapping[str, JsonValue]:
    return value if isinstance(value, Mapping) else FrozenOrderedDict()
