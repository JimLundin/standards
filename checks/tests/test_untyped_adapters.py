lazy from collections.abc import Sequence

from checks.core.policy import request
from checks.core.policy import run as execute
from tests.helpers import inputs, ran
lazy from checks.core.values import Inputs, Outcome


def run(arguments: Sequence[str], given: Inputs) -> Outcome:
    return ran(request, execute, arguments, given)


def test_direct_adapters_require_a_declared_schema() -> None:
    path = "src/settings.py"
    source = """\
from pydantic import TypeAdapter as Adapter
from typing import Any as Wildcard

adapter = Adapter(type=dict[str, Wildcard])
bare = Adapter(list)
typed = Adapter(dict[str, list[int]])
"""
    outcome = run(("python", "standards", path), inputs({path: source}))
    assert outcome.status == 1
    assert tuple(
        line_number
        for _, line_number, _ in (
            line.split(":", maxsplit=2) for line in outcome.lines[:-1]
        )
    ) == ("4", "5")


def test_a_schema_declared_as_a_model_is_allowed() -> None:
    path = "src/settings.py"
    source = """\
import pydantic as pd

class Settings(pd.BaseModel):
    enabled: bool

adapter = pd.TypeAdapter(Settings)
"""
    outcome = run(("python", "standards", path), inputs({path: source}))
    assert outcome.status == 0


def test_msgspec_requires_the_payload_type_on_functions_and_decoders() -> None:
    path = "src/codec.py"
    source = """from msgspec import json as codec
from msgspec.msgpack import Decoder as Reader

raw = codec.decode(data)
bare = Reader()
typed = codec.decode(data, type=Settings)
reader = Reader(Settings)
"""
    outcome = run(("python", "standards", path), inputs({path: source}))
    assert tuple(
        location
        for location, _, _ in (
            line.partition(": [") for line in outcome.lines[:-1]
        )
    ) == ("src/codec.py:4", "src/codec.py:5")
