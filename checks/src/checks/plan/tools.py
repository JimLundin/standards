import re
from dataclasses import dataclass
lazy from collections.abc import Mapping, Sequence

from ordered.types import FrozenList

from checks.base.values import required
from checks.plan.results import at_least
lazy from checks.plan.results import Tier
lazy from checks.plan.selection import Mode

PLACEHOLDER = "{}"


@dataclass(frozen=True, slots=True)
class Tool:
    pin: str
    version: FrozenList[str]
    install: str
    tier: Tier = "commit"


def probed(mode: Mode, tools: Sequence[Tool]) -> FrozenList[Tool]:
    return FrozenList(tools) if mode == "run" else FrozenList()


def due(tools: Sequence[Tool], tier: Tier) -> FrozenList[Tool]:
    return FrozenList(tool for tool in tools if at_least(tier, tool.tier))


def at_pin(found: str, pin: str) -> bool:
    pattern = rf"[^0-9.]{re.escape(pin)}[^0-9.]"
    return re.search(pattern, f" {found} ") is not None


def probe(tool: Tool, pins: Mapping[str, str]) -> FrozenList[str]:
    pin = required(pins, tool.pin)
    return FrozenList(word.replace(PLACEHOLDER, pin) for word in tool.version)


def mismatch(
    tool: Tool, pins: Mapping[str, str], found: str | None, source: str
) -> str | None:
    pin = required(pins, tool.pin)
    if found is not None and at_pin(found, pin):
        return None
    install = tool.install.replace(PLACEHOLDER, pin)
    seen = found if found is not None else "nothing"
    return (
        f"{seen} is not {tool.pin}={pin} from {source}; install it with:"
        f" {install}"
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


def jscpd_version(pins: Mapping[str, str], base: str | None) -> str:
    pin = required(pins, "JSCPD")
    return f"{pin} {base}" if base else pin
