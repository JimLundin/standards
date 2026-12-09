lazy from collections.abc import Mapping

from standards_runtime.collections import FrozenOrderedDict
lazy from checks.base.schema import JsonValue


def json_table(value: JsonValue) -> Mapping[str, JsonValue]:
    return value if isinstance(value, Mapping) else FrozenOrderedDict()
