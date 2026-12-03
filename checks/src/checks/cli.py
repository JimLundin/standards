import json
import os
import sys
import tempfile
import time
from argparse import ArgumentParser
from dataclasses import replace
from pathlib import Path
lazy from collections.abc import Sequence

from ordered import FrozenList, FrozenOrderedDict

from checks.base.decoding import DecodeError, decode_json
from checks.base.values import Inputs, Outcome, required
from checks.gates import python, rust, typescript
from checks.plan import verification
from checks.plan.arguments import (
    Flags,
    arguments_of,
    refusal,
    rejection,
    selection_of,
)
from checks.plan.declaration import Verdict
from checks.plan.tools import due
from checks.plan.verification import projected
from checks.rules.typescript.tsgolint import ScopeInputs, overlay
from checks.runtime import process
from checks.runtime.keying import Run
from checks.runtime.pins import (
    RUNTIME,
    python_folder,
    read_pins,
    standards,
    unpinned,
)
from checks.runtime.revision import commit
from checks.runtime.runner import Host
from checks.runtime.runner import run as run_gate
from checks.runtime.stream import answer
lazy from checks.base.sides import Language
lazy from checks.plan.arguments import Arguments
lazy from checks.plan.declaration import Gate
lazy from checks.plan.tools import Pins, Tool

GATES: FrozenOrderedDict[Language, Gate] = FrozenOrderedDict({
    "python": python.GATE,
    "rust": rust.GATE,
    "typescript": typescript.GATE,
})


def read(paths: FrozenList[str]) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(
        (path, Path(path).read_bytes().decode().replace("\r\n", "\n"))
        for path in paths
        if Path(path).is_file()
    )


def compiler_scope(config: str) -> ScopeInputs:
    included = os.environ.get("STANDARDS_COMPILER_FILES")
    resolved = os.environ.get("STANDARDS_COMPILER_RESOLVED")
    if included and resolved:
        return ScopeInputs(
            merged_path=config, included=included, resolved=resolved
        )
    message = (
        "Compiler scope requires both the included files and resolved config"
    )
    raise DecodeError(message)


def tsgolint(config: str, original: str, command: Sequence[str]) -> int:
    try:
        scope = compiler_scope(config)
        inputs = Inputs(
            texts=read(
                FrozenList((config, original, scope.included, scope.resolved))
            ),
            cwd=str(Path.cwd()),
            stdin=sys.stdin.read(),
        )
        outcome = overlay(config, original, scope, inputs)
    except DecodeError as error:
        _ = sys.stderr.write(f"{typescript.TSGOLINT}: {error}\n")
        return 1
    for payload in outcome.lines:
        if status := process.pipe(payload.encode(), *command):
            return status
    return outcome.status


USAGE = (
    "usage: checks gate {python,rust,typescript} ... |"
    " checks verify-plan github STATUS | checks typescript-tools [--install]"
)
GATE_USAGE = (
    "checks gate {python,rust,typescript} [commit|step|release]"
    " [--no-cache|--verify|--verify-plan|--affected] [--checks=NAME,...]"
    " [--suite=NAME|--suites=NAME,...] [--duplication-base=REV] [project]"
)


def gate_parser() -> ArgumentParser:
    parser = ArgumentParser(
        prog="checks gate", usage=GATE_USAGE, allow_abbrev=False
    )
    _ = parser.add_argument(
        "language", choices=("python", "rust", "typescript")
    )
    _ = parser.add_argument("words", nargs="*")
    for flag in ("--no-cache", "--verify", "--verify-plan", "--affected"):
        _ = parser.add_argument(flag, action="store_true")
    _ = parser.add_argument("--checks", metavar="NAME,...")
    _ = parser.add_argument("--suite", metavar="NAME")
    _ = parser.add_argument("--suites", metavar="NAME,...")
    _ = parser.add_argument("--duplication-base", metavar="REV")
    return parser


def gate_arguments(argv: Sequence[str]) -> Arguments:
    parser = gate_parser()
    parsed = vars(parser.parse_intermixed_args(argv))
    flags = decode_json(json.dumps(parsed), Flags)
    if message := rejection(flags):
        parser.error(message)
    arguments = arguments_of(flags)
    if message := refusal(arguments, os.environ):
        parser.error(message)
    if not Path(arguments.project).is_dir():
        parser.error(f"{arguments.project} is no project folder")
    base = arguments.duplication_base
    if base is None:
        return arguments
    resolved = commit(arguments.project, base)
    if resolved is None:
        parser.error(
            f"--duplication-base cannot resolve {base} to a git commit"
        )
    return replace(arguments, duplication_base=resolved)


def gate_tools(arguments: Arguments, home: Path) -> FrozenList[Tool]:
    match arguments.language:
        case "python":
            declared = python.tools(home.as_posix())
        case "rust":
            declared = rust.tools(home.as_posix())
        case "typescript":
            declared = typescript.tools(home.as_posix())
    return due(FrozenList((*RUNTIME, *declared)), arguments.tier)


def told(text: str) -> None:
    _ = sys.stdout.write(text)
    _ = sys.stdout.flush()


def host(pins: Pins) -> Host:
    return Host(
        environment=FrozenOrderedDict(os.environ),
        python=python_folder(pins.python),
        clock=time.monotonic,
        present=process.present,
        execute=process.logged,
        write=told,
        tell=sys.stderr.write,
    )


def unlocked(arguments: Arguments, home: Path, pins: Pins) -> str | None:
    if arguments.language != "typescript":
        return None
    return typescript.unlocked(home.as_posix(), pins.versions)


def gate(argv: Sequence[str]) -> int:
    arguments = gate_arguments(argv)
    home = standards()
    try:
        pins = read_pins(home)
    except DecodeError as error:
        _ = sys.stderr.write(f"checks gate: {error}\n")
        return 2
    os.environ.update(UV_PYTHON=pins.python)
    os.chdir(arguments.project)
    message = unpinned(gate_tools(arguments, home), pins, home) or unlocked(
        arguments, home, pins
    )
    if message:
        _ = sys.stderr.write(f"{message}\n")
        if arguments.mode == "verify-plan":
            answer(told, projected((), (message,)))
        return 2
    started = Run(
        gate=required(GATES, arguments.language),
        selection=selection_of(arguments, os.environ),
        project=str(Path.cwd()),
        home=str(home),
        pins=pins.versions,
        logs=tempfile.mkdtemp(),
        duplication_base=arguments.duplication_base,
    )
    return run_gate(started, host(pins))


def tools_failure(found: Verdict, log: Path) -> int:
    if log.is_file():
        _ = sys.stderr.write(log.read_text(encoding="utf-8", errors="replace"))
    fix = f"; fix: {found.fix}" if found.fix else ""
    _ = sys.stderr.write(f"{found.reason}{fix}\n")
    return 1


def typescript_install(home: str) -> int:
    with tempfile.TemporaryDirectory() as logs:
        log = Path(logs, "npm.log")
        try:
            found = typescript.installed_tools(home, str(log))
        except OSError as error:
            found = Verdict("failed", str(error))
        if isinstance(found, Verdict):
            return tools_failure(found, log)
    return 0


def typescript_tools(*, install: bool) -> int:
    home = standards().as_posix()
    try:
        message = typescript.unlocked(home, read_pins(Path(home)).versions)
    except DecodeError as error:
        message = str(error)
    if message:
        _ = sys.stderr.write(f"checks typescript-tools: {message}\n")
        return 2
    if install and (status := typescript_install(home)):
        return status
    told(f"{typescript.tools_folder(home)}\n")
    return 0


def launched(flags: Sequence[str]) -> int:
    binary = os.environ.get(typescript.TSGOLINT_BINARY)
    config = os.environ.get(typescript.MERGED_COMPILER)
    if not binary or not config:
        needed = (
            f"{typescript.TSGOLINT_BINARY} and {typescript.MERGED_COMPILER}"
        )
        _ = sys.stderr.write(
            f"{typescript.TSGOLINT}: run it through the TypeScript gate's lint, which sets {needed}\n"
        )
        return 2
    return tsgolint(config, typescript.COMPILER, (binary, *flags))


def main() -> int:
    program, *given = sys.argv
    arguments = FrozenList(given)
    if Path(program).stem == typescript.TSGOLINT:
        return launched(arguments)
    return commanded(arguments)


def commanded(arguments: FrozenList[str]) -> int:
    match tuple(arguments):
        case ("gate", *rest):
            return gate(rest)
        case ("typescript-tools", *flags) if flags in ([], ["--install"]):
            return typescript_tools(install=bool(flags))
        case ("verify-plan", "github", code):
            try:
                outcome = verification.github(code, sys.stdin.read())
            except DecodeError as error:
                outcome = Outcome(
                    FrozenList((f"verify-plan: {error}",)), status=1
                )
        case _:
            _ = sys.stderr.write(f"{USAGE}\n")
            return 2
    _ = sys.stdout.buffer.write(
        "".join(f"{line}\n" for line in outcome.lines).encode()
    )
    return outcome.status
