from dataclasses import dataclass
from pathlib import Path
from typing import Final, final
lazy from collections.abc import Sequence

from ordered.types import FrozenList, FrozenOrderedDict

from checks.base.schema import InvalidInputError
from checks.base.values import required
from checks.plan.tools import Tool, mismatch, probe
from checks.plan.units import pins_of
from checks.runtime.process import run

PINS: Final = "tools.env"
PYTHON: Final = "PYTHON"
RUNTIME: Final = FrozenList((
    Tool("UV", FrozenList(("uv", "--version")), "uv self update {}"),
    Tool(
        "PYTHON",
        FrozenList(("uv", "run", "--no-project", "-q", "python", "-V")),
        "uv python install {}",
    ),
))


@final
@dataclass(frozen=True, slots=True)
class Pins:
    python: str
    versions: FrozenOrderedDict[str, str]


def decode_pins(text: str) -> Pins:
    versions = pins_of(text)
    if PYTHON not in versions:
        message = "tools.env pins no PYTHON; fix: add a PYTHON=version line"
        raise InvalidInputError(message)
    return Pins(python=required(versions, PYTHON), versions=versions)


def standards() -> Path:
    return next(
        folder
        for folder in Path(__file__).resolve().parents
        if (folder / PINS).is_file()
    )


def read_pins(home: Path) -> Pins:
    return decode_pins((home / PINS).read_text(encoding="utf-8"))


def installed(argv: Sequence[str]) -> str | None:
    try:
        probed = run(*argv)
    except OSError:
        return None
    if probed.returncode != 0:
        return None
    return next(iter(f"{probed.stdout}{probed.stderr}".splitlines()), "")


def unpinned(tools: Sequence[Tool], pins: Pins, home: Path) -> str | None:
    source = str(home / PINS)
    return next(
        (
            message
            for tool in tools
            if (
                message := mismatch(
                    tool,
                    pins.versions,
                    installed(probe(tool, pins.versions)),
                    source,
                )
            )
            is not None
        ),
        None,
    )


def python_folder(pin: str) -> str | None:
    try:
        found = run("uv", "python", "find", "--no-project", pin)
    except OSError:
        return None
    path = found.stdout.strip()
    if found.returncode != 0 or not path:
        return None
    return str(Path(path).resolve().parent)


def selected(pins: Pins) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict({"UV_PYTHON": pins.python})


def interpreter(pins: Pins) -> str | None:
    return python_folder(pins.python)
