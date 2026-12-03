import os
import sys
from dataclasses import replace
from pathlib import Path
lazy from collections.abc import Sequence

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks import mtimes, notes, process, unused
from checks.core.exceptions import exceptions_in, mixed_unused
from checks.core.shell_data import (
    paths,
    paths_wanted,
    projection_wanted,
    projections,
    scalar_stream,
)
from checks.core.tool_config import filter_vulture
from checks.core.tools import request, run
from checks.core.tsgolint import compiler_scope, overlay, overlay_wanted
from checks.core.values import (
    Inputs,
    InvalidInputError,
    Outcome,
    operands,
    option,
)
from checks.schemas import decoded, gathered, settled


def read(paths: FrozenList[str]) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(
        (path, Path(path).read_bytes().decode().replace("\r\n", "\n"))
        for path in paths
        if Path(path).is_file()
    )


def gather(arguments: FrozenList[str]) -> Inputs:
    inputs = gathered(
        request,
        read,
        arguments,
        Inputs(cwd=str(Path.cwd())),
        FrozenOrderedSet[str](),
    )
    if request(arguments, inputs).stdin:
        return settled(
            request, arguments, replace(inputs, stdin=sys.stdin.read())
        )
    return inputs


def vulture(arguments: FrozenList[str]) -> Outcome:
    found = unused.findings(arguments)
    if found is None:
        return Outcome(status=1)
    command = FrozenList(("filter-vulture", *arguments))
    inputs = gathered(
        request,
        read,
        command,
        Inputs(cwd=str(Path.cwd())),
        FrozenOrderedSet[str](),
    )
    paths = operands(arguments)
    paired = option(arguments, "--side=") == "sources" and mixed_unused(
        exceptions_in(inputs).entries, paths
    )
    other = (
        unused.findings(FrozenList(("--side=tests", *paths)))
        if paired
        else None
    )
    stdin = "".join(f"{line}\n" for line in found)
    outcome = filter_vulture(arguments, replace(inputs, stdin=stdin), other)
    failed = bool(outcome.lines) or (paired and other is None)
    return replace(outcome, status=1 if failed else 0)


def dispatch(arguments: FrozenList[str]) -> Outcome:
    command = next(iter(arguments), "")
    match command:
        case "notes":
            return notes.run(arguments[1:], ".")
        case "mtimes":
            return mtimes.run(arguments[1:], ".")
        case "vulture":
            return vulture(arguments[1:])
        case _:
            return run(arguments, gather(arguments))


def project_shell(kind: str, path: str, target: str) -> int:
    try:
        text = Path(path).read_text(encoding="utf-8")
        columns = projections(
            kind,
            text,
            decoded(projection_wanted(kind, text), FrozenOrderedDict()),
        )
        directory = Path(target)
        directory.mkdir(exist_ok=True)
        for name, payload in columns.items():
            _ = (directory / name).write_bytes(payload)
    except (OSError, ValueError) as error:
        _ = sys.stderr.write(f"{path}: invalid {kind} data {error}\n")
        return 1
    return 0


def shell_paths(path: str) -> int:
    try:
        text = Path(path).read_text(encoding="utf-8")
        known = decoded(paths_wanted(text), FrozenOrderedDict())
        payload = scalar_stream(paths(text, known))
    except (OSError, ValueError) as error:
        _ = sys.stderr.write(f"{path}: invalid paths data {error}\n")
        return 1
    _ = sys.stdout.buffer.write(payload)
    return 0


def tsgolint(config: str, original: str, command: Sequence[str]) -> int:
    try:
        scope = compiler_scope(
            config,
            os.environ.get("STANDARDS_COMPILER_FILES"),
            os.environ.get("STANDARDS_COMPILER_RESOLVED"),
        )
        evidence = (scope.included, scope.resolved) if scope else ()
        inputs = Inputs(
            texts=read(FrozenList((config, original, *evidence))),
            cwd=str(Path.cwd()),
            stdin=sys.stdin.read(),
        )
        known = decoded(
            overlay_wanted(config, scope, inputs), FrozenOrderedDict()
        )
        outcome = overlay(
            config, original, scope, replace(inputs, records=known)
        )
    except InvalidInputError as error:
        _ = sys.stderr.write(f"tsgolint-run: {error}\n")
        return 1
    for payload in outcome.lines:
        if status := process.pipe(payload.encode(), *command):
            return status
    return outcome.status


def main() -> int:
    arguments = FrozenList(sys.argv[1:])
    match tuple(arguments):
        case ("shell-project", kind, path, target):
            return project_shell(kind, path, target)
        case ("shell-fields", "paths", path):
            return shell_paths(path)
        case ("tsgolint-run", binary, config, original, *flags):
            return tsgolint(config, original, (binary, *flags))
        case _:
            pass
    try:
        outcome = dispatch(arguments)
    except InvalidInputError as error:
        command = next(iter(arguments), "checks")
        outcome = Outcome(FrozenList((f"{command}: {error}",)), status=1)
    for path, text in outcome.writes.items():
        _ = Path(path).write_bytes(text.encode())
    _ = sys.stdout.buffer.write(
        "".join(f"{line}\n" for line in outcome.lines).encode()
    )
    return outcome.status
