import re
from dataclasses import dataclass
lazy from collections.abc import Sequence

from ordered import FrozenList, FrozenOrderedDict

from checks.base.decoding import DecodeError
from checks.base.values import required
from checks.plan.arguments import at_least
from checks.plan.units import pins_of
lazy from checks.plan.arguments import Tier

PYTHON = "PYTHON"
PLACEHOLDER = "{}"


@dataclass(frozen=True, slots=True)
class Pins:
    python: str
    versions: FrozenOrderedDict[str, str]


@dataclass(frozen=True, slots=True)
class Tool:
    pin: str
    version: FrozenList[str]
    install: str
    tier: Tier = "commit"


def decode_pins(text: str) -> Pins:
    versions = pins_of(text)
    if PYTHON not in versions:
        message = "tools.env pins no PYTHON; fix: add a PYTHON=version line"
        raise DecodeError(message)
    return Pins(python=required(versions, PYTHON), versions=versions)


def due(tools: Sequence[Tool], tier: Tier) -> FrozenList[Tool]:
    return FrozenList(tool for tool in tools if at_least(tier, tool.tier))


def at_pin(found: str, pin: str) -> bool:
    pattern = rf"[^0-9.]{re.escape(pin)}[^0-9.]"
    return re.search(pattern, f" {found} ") is not None


def mismatch(tool: Tool, pins: Pins, found: str, source: str) -> str | None:
    pin = required(pins.versions, tool.pin)
    if at_pin(found, pin):
        return None
    install = tool.install.replace(PLACEHOLDER, pin)
    return (
        f"{found} is not {tool.pin}={pin} from {source}; install it with:"
        f" {install}"
    )
