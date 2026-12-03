import re
from dataclasses import dataclass
lazy from collections.abc import Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedDict

from checks.base.schema import InvalidInputError
from checks.base.values import required
from checks.plan.results import at_least
from checks.plan.units import pins_of
lazy from checks.plan.results import Tier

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
        raise InvalidInputError(message)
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


def program_of(tool: Tool) -> str:
    first, *rest = tool.version
    return "-".join((first, *rest[:1])) if first == "cargo" else first


def install_fix(
    program: str, tools: Sequence[Tool], pins: Mapping[str, str]
) -> str:
    found = next(
        (
            tool
            for tool in tools
            if program_of(tool) == program and tool.pin in pins
        ),
        None,
    )
    if found is None:
        return f"install {program}"
    return (
        f"run {found.install.replace(PLACEHOLDER, required(pins, found.pin))}"
    )


def cache_parts(
    variables: Mapping[str, str], home: str, *, windows: bool
) -> FrozenList[str]:
    if cache := variables.get("STANDARDS_CACHE"):
        return FrozenList((cache,))
    local = variables.get("LOCALAPPDATA")
    if local and windows:
        return FrozenList((local, "standards"))
    xdg = variables.get("XDG_CACHE_HOME")
    return FrozenList(
        (xdg, "standards") if xdg else (home, ".cache", "standards")
    )
