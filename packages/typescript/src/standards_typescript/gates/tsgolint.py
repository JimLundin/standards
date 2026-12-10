import sys
from pathlib import Path
from typing import TextIO
lazy from collections.abc import Sequence

from checks.base.schema import Malformed, valid
from checks.runtime import process
from checks.runtime.decoder import decode_json
from standards_runtime.collections import FrozenList
from standards_runtime.results import Err, Ok, Result

from standards_typescript.gates.typescript import COMPILER, TSGOLINT
from standards_typescript.rules.tsgolint import (
    HeadlessPayload,
    Launch,
    MergedConfig,
    Overlay,
    ResolvedConfig,
    overlay,
)


def read(path: str) -> str | None:
    if not Path(path).is_file():
        return None
    return Path(path).read_bytes().decode().replace("\r\n", "\n")


def overlaid(
    launch: Launch, *, original: str, cwd: str
) -> Result[Overlay, Malformed]:
    paths = (launch.merged, original, launch.included, launch.resolved)
    match FrozenList(read(path) for path in paths):
        case (
            str() as merged,
            str() as compiler,
            str() as included,
            str() as resolved,
        ):
            return Ok(
                value=Overlay(
                    merged_path=launch.merged,
                    merged=decode_json(merged, schema=MergedConfig),
                    original=compiler,
                    included=included,
                    resolved=decode_json(resolved, schema=ResolvedConfig),
                    cwd=cwd,
                )
            )
        case _:
            missing = f"reads {', '.join(paths)}, and one of them is missing"
            return Err(error=Malformed(message=missing))


def refused(error: Malformed) -> int:
    _ = sys.stderr.write(f"{TSGOLINT}: {error.message}\n")
    return 1


def tsgolint(
    launch: Launch, *, flags: Sequence[str], stdin: TextIO, cwd: str
) -> int:
    found = overlaid(launch, original=str(Path(cwd, COMPILER)), cwd=cwd)
    if isinstance(found, Err):
        return refused(found.error)
    outcome = overlay(
        found.value, headless=decode_json(stdin.read(), schema=HeadlessPayload)
    )
    if isinstance(outcome, Err):
        return refused(outcome.error)
    for payload in outcome.value.lines:
        if status := process.pipe(payload.encode(), launch.binary, *flags):
            return status
    return outcome.value.status


def launched(given: Sequence[str], *, stdin: TextIO, cwd: str) -> int:
    match given:
        case [launcher, *flags] if Path(cwd, f"{launcher}.json").is_file():
            text = Path(cwd, f"{launcher}.json").read_text(encoding="utf-8")
            launch = valid(decode_json(text, schema=Launch))
            if isinstance(launch, Err):
                return refused(launch.error)
            return tsgolint(launch.value, flags=flags, stdin=stdin, cwd=cwd)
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
