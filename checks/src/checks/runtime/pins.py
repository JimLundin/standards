from pathlib import Path
from typing import Final, final
lazy from collections.abc import Sequence

from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.records import record

from checks.base.schema import Malformed
from checks.base.values import required
from checks.plan.declaration import Finished, Invocation
from checks.plan.tools import Tool, mismatch, probe
from checks.plan.units import pins_of
lazy from checks.runtime.shell import Shell

PINS: Final = "tools.env"
PYTHON: Final = "PYTHON"
RUNTIME: Final = FrozenList((
    Tool(
        pin="UV",
        version=FrozenList(("uv", "--version")),
        install="uv self update {}",
    ),
    Tool(
        pin="PYTHON",
        version=FrozenList(("uv", "run", "--no-project", "-q", "python", "-V")),
        install="uv python install {}",
    ),
))


@final
@record
class Pins:
    python: str
    versions: FrozenOrderedDict[str, str]


def decode_pins(text: str) -> Pins | Malformed:
    versions = pins_of(text)
    if PYTHON not in versions:
        message = "tools.env pins no PYTHON; fix: add a PYTHON=version line"
        return Malformed(message=message)
    return Pins(python=required(versions, key=PYTHON), versions=versions)


def standards() -> Path:
    return next(
        folder
        for folder in Path(__file__).resolve().parents
        if (folder / PINS).is_file()
    )


def read_pins(home: Path) -> Pins | Malformed:
    return decode_pins((home / PINS).read_text(encoding="utf-8"))


def probed(shell: Shell, *, argv: Sequence[str]) -> Finished:
    return shell.tools.run(
        Invocation(
            argv=FrozenList(argv), cwd=shell.folder, env=shell.environment
        )
    )


def installed(shell: Shell, *, argv: Sequence[str]) -> str | None:
    found = probed(shell, argv=argv)
    if found.status != 0:
        return None
    printed = (found.stdout + found.stderr).decode(errors="replace")
    return next(iter(printed.splitlines()), "")


def unpinned(
    shell: Shell, *, tools: Sequence[Tool], pins: Pins, home: Path
) -> str | None:
    source = str(home / PINS)
    return next(
        (
            message
            for tool in tools
            if (
                message := mismatch(
                    tool,
                    pins=pins.versions,
                    found=installed(
                        shell, argv=probe(tool, pins=pins.versions)
                    ),
                    source=source,
                )
            )
            is not None
        ),
        None,
    )


def interpreter(shell: Shell, *, pins: Pins) -> str | None:
    found = probed(
        shell, argv=("uv", "python", "find", "--no-project", pins.python)
    )
    path = found.stdout.decode(errors="replace").strip()
    if found.status != 0 or not path:
        return None
    return str(Path(path).resolve().parent)


def selected(pins: Pins) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict({"UV_PYTHON": pins.python})
