import sys
from asyncio import to_thread
from functools import partial
from pathlib import Path
from typing import TextIO
lazy from collections.abc import Sequence

from checks.runtime import process
from std.decode import decode_json
from std.effect import Effect, each, effect
from std.result import Err, Ok, Result
from std.runtime import run
from std.schema import Malformed
lazy from checks.base.values import Outcome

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


@effect
async def present(path: str, *, paths: Sequence[str]) -> Result[str, Malformed]:
    text = await to_thread(read, path)
    if text is not None:
        return Ok(value=text)
    missing = f"reads {', '.join(paths)}, and one of them is missing"
    return Err(error=Malformed(message=missing))


def overlay_of(found: Sequence[str], *, launch: Launch, cwd: str) -> Overlay:
    merged, compiler, included, resolved = found
    return Overlay(
        merged_path=launch.merged,
        merged=decode_json(merged, schema=MergedConfig),
        original=compiler,
        included=included,
        resolved=decode_json(resolved, schema=ResolvedConfig),
        cwd=cwd,
    )


def overlaid(
    launch: Launch, *, original: str, cwd: str
) -> Effect[Overlay, Malformed]:
    paths = (launch.merged, original, launch.included, launch.resolved)
    texts = each(partial(present, paths=paths))
    return texts(paths) >> partial(overlay_of, launch=launch, cwd=cwd)


def refused(error: Malformed) -> int:
    _ = sys.stderr.write(f"{TSGOLINT}: {error.message}\n")
    return 1


def piped(found: Outcome, *, launch: Launch, flags: Sequence[str]) -> int:
    for payload in found.lines:
        if status := process.pipe(payload.encode(), launch.binary, *flags):
            return status
    return found.status


def headless(found: Overlay, *, stdin: TextIO) -> Result[Outcome, Malformed]:
    return overlay(
        found, headless=decode_json(stdin.read(), schema=HeadlessPayload)
    )


def tsgolint(
    launch: Launch, *, flags: Sequence[str], stdin: TextIO, cwd: str
) -> int:
    linted = (
        overlaid(launch, original=str(Path(cwd, COMPILER)), cwd=cwd)
        >> partial(headless, stdin=stdin)
        >> partial(piped, launch=launch, flags=flags)
        | refused
    )
    match run(linted):
        case Ok(value=status):
            return status
        case never:
            return never.error


def launched(given: Sequence[str], *, stdin: TextIO, cwd: str) -> int:
    match given:
        case [launcher, *flags] if Path(cwd, f"{launcher}.json").is_file():
            text = Path(cwd, f"{launcher}.json").read_text(encoding="utf-8")
            launch = decode_json(text, schema=Launch)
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
