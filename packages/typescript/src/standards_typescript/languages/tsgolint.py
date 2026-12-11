import sys
from pathlib import Path
from typing import TextIO
lazy from collections.abc import Sequence

from checks.runtime import process
from std.collections import FrozenList
from std.decode import decode_json
from std.effect import Steps, do, settled
from std.result import Err, Ok, Result
from std.runtime import run
from std.schema import Malformed

from standards_typescript.languages.typescript import COMPILER, TSGOLINT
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


@do
def tsgolint(
    text: str, *, flags: Sequence[str], stdin: TextIO, cwd: str
) -> Steps[int, Malformed]:
    launch = yield from settled(decode_json(text, schema=Launch))
    original = str(Path(cwd, COMPILER))
    found = yield from settled(overlaid(launch, original=original, cwd=cwd))
    headless = decode_json(stdin.read(), schema=HeadlessPayload)
    outcome = yield from settled(overlay(found, headless=headless))
    for payload in outcome.lines:
        if status := process.pipe(payload.encode(), launch.binary, *flags):
            return status
    return outcome.status


def launched(given: Sequence[str], *, stdin: TextIO, cwd: str) -> int:
    match given:
        case [launcher, *flags] if Path(cwd, f"{launcher}.json").is_file():
            text = Path(cwd, f"{launcher}.json").read_text(encoding="utf-8")
            linted = tsgolint(text, flags=flags, stdin=stdin, cwd=cwd)
            return run(linted | refused).value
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
