from pathlib import Path
lazy from collections.abc import Sequence

from ordered.types import FrozenList

from checks.plan.tools import Tool, decode_pins, mismatch
from checks.runtime.process import run
lazy from checks.plan.tools import Pins

PINS = "tools.env"
RUNTIME = FrozenList((
    Tool("UV", FrozenList(("uv", "--version")), "uv self update {}"),
    Tool(
        "PYTHON",
        FrozenList(("uv", "run", "--no-project", "-q", "python", "-V")),
        "uv python install {}",
    ),
))


def standards() -> Path:
    return next(
        folder
        for folder in Path(__file__).resolve().parents
        if (folder / PINS).is_file()
    )


def read_pins(home: Path) -> Pins:
    return decode_pins((home / PINS).read_text(encoding="utf-8"))


def installed(tool: Tool) -> str | None:
    try:
        probed = run(*tool.version)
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
            if (found := installed(tool)) is not None
            and (message := mismatch(tool, pins, found, source)) is not None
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
