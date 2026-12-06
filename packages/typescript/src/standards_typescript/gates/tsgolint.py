import os
import sys
from pathlib import Path
lazy from collections.abc import Sequence

from checks.base.schema import InvalidInputError
from checks.base.values import required
from checks.runtime import process
from checks.runtime.decoder import decode_json
from ordered.types import FrozenList, FrozenOrderedDict

from standards_typescript.gates.typescript import (
    COMPILER,
    MERGED_COMPILER,
    TSGOLINT,
    TSGOLINT_BINARY,
)
from standards_typescript.rules.tsgolint import (
    HeadlessPayload,
    MergedConfig,
    Overlay,
    ResolvedConfig,
    compiler_scope,
    overlay,
)


def read(paths: FrozenList[str]) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(
        (path, Path(path).read_bytes().decode().replace("\r\n", "\n"))
        for path in paths
        if Path(path).is_file()
    )


def overlaid(config: str, original: str) -> Overlay:
    scope = compiler_scope(
        os.environ.get("STANDARDS_COMPILER_FILES"),
        os.environ.get("STANDARDS_COMPILER_RESOLVED"),
    )
    found = read(FrozenList((config, original, scope.included, scope.resolved)))
    return Overlay(
        merged_path=config,
        merged=decode_json(required(found, config), MergedConfig),
        original=required(found, original),
        included=required(found, scope.included),
        resolved=decode_json(required(found, scope.resolved), ResolvedConfig),
        cwd=str(Path.cwd()),
    )


def tsgolint(config: str, original: str, command: Sequence[str]) -> int:
    try:
        outcome = overlay(
            overlaid(config, original),
            decode_json(sys.stdin.read(), HeadlessPayload),
        )
    except InvalidInputError as error:
        _ = sys.stderr.write(f"{TSGOLINT}: {error}\n")
        return 1
    for payload in outcome.lines:
        if status := process.pipe(payload.encode(), *command):
            return status
    return outcome.status


def launched(flags: Sequence[str]) -> int:
    binary = os.environ.get(TSGOLINT_BINARY)
    config = os.environ.get(MERGED_COMPILER)
    if not binary or not config:
        needed = f"{TSGOLINT_BINARY} and {MERGED_COMPILER}"
        _ = sys.stderr.write(
            f"{TSGOLINT}: run it through the TypeScript gate's lint, which sets {needed}\n"
        )
        return 2
    return tsgolint(config, COMPILER, (binary, *flags))


def main() -> int:
    _, *flags = sys.argv
    return launched(flags)
