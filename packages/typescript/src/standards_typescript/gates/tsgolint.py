import sys
from pathlib import Path
from typing import TextIO
lazy from collections.abc import Sequence

from checks.base.schema import Malformed, valid
from checks.base.values import required
from checks.runtime import process
from checks.runtime.decoder import decode_json
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.results import Err, Ok

from standards_typescript.gates.typescript import COMPILER, TSGOLINT
from standards_typescript.rules.tsgolint import (
    HeadlessPayload,
    Launch,
    MergedConfig,
    Overlay,
    ResolvedConfig,
    overlay,
)


def read(paths: Sequence[str]) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(
        (path, Path(path).read_bytes().decode().replace("\r\n", "\n"))
        for path in paths
        if Path(path).is_file()
    )


def overlaid(launch: Launch, *, original: str, cwd: str) -> Overlay:
    config = launch.merged
    included, resolved = launch.included, launch.resolved
    found = read(FrozenList((config, original, included, resolved)))
    return Overlay(
        merged_path=config,
        merged=decode_json(required(found, key=config), schema=MergedConfig),
        original=required(found, key=original),
        included=required(found, key=included),
        resolved=decode_json(
            required(found, key=resolved), schema=ResolvedConfig
        ),
        cwd=cwd,
    )


def refused(error: Malformed) -> int:
    _ = sys.stderr.write(f"{TSGOLINT}: {error.message}\n")
    return 1


def tsgolint(
    launch: Launch, *, flags: Sequence[str], stdin: TextIO, cwd: str
) -> int:
    found = overlay(
        overlaid(launch, original=str(Path(cwd, COMPILER)), cwd=cwd),
        headless=decode_json(stdin.read(), schema=HeadlessPayload),
    )
    if isinstance(found, Err):
        return refused(found.error)
    outcome = found.value
    for payload in outcome.lines:
        if status := process.pipe(payload.encode(), launch.binary, *flags):
            return status
    return outcome.status


def launched(given: Sequence[str], *, stdin: TextIO, cwd: str) -> int:
    match given:
        case [launcher, *flags] if Path(cwd, f"{launcher}.json").is_file():
            text = Path(cwd, f"{launcher}.json").read_text(encoding="utf-8")
            match valid(decode_json(text, schema=Launch)):
                case Ok(value=launch):
                    return tsgolint(launch, flags=flags, stdin=stdin, cwd=cwd)
                case Err(error=error):
                    return refused(error)
        case _:
            told = (
                f"{TSGOLINT}: run it through the TypeScript lint, which gives"
                " it the file of its settings\n"
            )
            _ = sys.stderr.write(told)
            return 2


def main() -> int:
    _, *given = sys.argv
    return launched(given, stdin=sys.stdin, cwd=str(Path.cwd()))
