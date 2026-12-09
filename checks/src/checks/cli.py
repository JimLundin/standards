import os
import sys
from argparse import ArgumentParser
from dataclasses import dataclass, replace
from functools import partial
from importlib.metadata import entry_points
from json import dumps
from pathlib import Path
from tempfile import mkdtemp
from time import monotonic
from typing import Final, Protocol, final
lazy from collections.abc import Callable, Sequence

from ordered.types import FrozenList, FrozenOrderedDict

from checks.base.schema import InvalidInputError, valid
from checks.base.values import required
from checks.plan.parts import PartDocument, failures
from checks.plan.parts import load as load_parts
from checks.plan.selection import STAGES, Selection
from checks.plan.suites import SUITES
from checks.runtime.decoder import decode_json, decode_toml, optional
from checks.runtime.forks import concurrently
from checks.runtime.keying import warmed
from checks.runtime.package import Package, Run
from checks.runtime.pins import (
    RUNTIME,
    interpreter,
    read_pins,
    selected,
    standards,
    unpinned,
)
from checks.runtime.process import SUBPROCESSES
from checks.runtime.runner import Host, Remote, synced
from checks.runtime.runner import run as run_part
from checks.runtime.shell import Shell
lazy from checks.plan.parts import Part, Parts
lazy from checks.plan.selection import Mode, Stage
lazy from checks.runtime.forks import Task
lazy from checks.runtime.notes import Failure
lazy from checks.runtime.pins import Pins

LANGUAGES: Final = "standards.languages"
ROOT: Final = "."


class EntryPoint(Protocol):
    @property
    def value(self) -> str: ...

    def load(self) -> object: ...


def declared(found: object, source: str) -> Package:
    if isinstance(found, Package):
        return found
    message = f"{source} is no language package; fix: register a Package under {LANGUAGES}"
    raise InvalidInputError(message)


def loaded(point: EntryPoint) -> Package:
    return declared(point.load(), point.value)


def languages() -> FrozenOrderedDict[str, Callable[[], Package]]:
    points = sorted(entry_points(group=LANGUAGES), key=lambda found: found.name)
    return FrozenOrderedDict(
        (point.name, partial(loaded, point)) for point in points
    )


def package_of(language: str) -> Package:
    return required(languages(), language)()


def told(text: str) -> None:
    _ = sys.stdout.write(text)
    _ = sys.stdout.flush()


def complain(lines: Sequence[str]) -> None:
    _ = sys.stderr.write("".join(f"{line}\n" for line in lines))


def host(shell: Shell, pins: Pins) -> Host:
    return Host(
        interpreter=interpreter(shell, pins),
        clock=shell.clock,
        write=shell.write,
        tell=shell.tell,
    )


def unready(
    found: Package, shell: Shell, pins: Pins, project: str
) -> str | None:
    home = shell.home
    tools = FrozenList((*RUNTIME, *found.tools(home.as_posix(), project)))
    return unpinned(
        replace(shell, folder=project), tools, pins, home
    ) or found.unready(home.as_posix(), pins.versions)


def blocked(
    found: Package, part: Part, mode: Mode, shell: Shell, pins: Pins
) -> bool:
    project = str(Path(shell.folder, part.path))
    message = unready(found, shell, pins, project) if mode == "run" else None
    if message is not None:
        _ = shell.tell(f"{part.path}: {message}\n")
    return message is not None


def launched(
    found: Package, part: Part, selection: Selection, shell: Shell, pins: Pins
) -> int:
    if blocked(found, part, selection.mode, shell, pins):
        return 2
    started = Run(
        package=found,
        selection=selection,
        project=str(Path(shell.folder, part.path).resolve()),
        home=str(shell.home),
        pins=pins.versions,
        logs=mkdtemp(),
        tools=shell.tools,
        environment=shell.environment,
    )
    return run_part(started, host(shell, pins), shell.unfetched)


def checked(part: Part, selection: Selection, shell: Shell, pins: Pins) -> int:
    try:
        found = required(shell.languages, part.language)()
    except InvalidInputError as error:
        _ = shell.tell(f"{part.path}: {error}\n")
        return 2
    return launched(found, part, selection, shell, pins)


def read_parts(shell: Shell) -> Parts | None:
    path = Path(shell.folder, SUITES)
    text = path.read_text(encoding="utf-8") if path.is_file() else None
    found = load_parts(
        optional(decode_toml, text, PartDocument), FrozenList(shell.languages)
    )
    if found.problems:
        complain(found.problems)
        return None
    return found


def chosen(loaded: Parts, given: Sequence[str]) -> FrozenList[Part] | None:
    paths = FrozenList(part.path for part in loaded.entries)
    if unknown := FrozenList(path for path in given if path not in paths):
        complain(
            FrozenList(
                (
                    f"checks run: {path} is no part of {SUITES}; fix: name"
                    f" one of {', '.join(paths)}"
                )
                for path in unknown
            )
        )
        return None
    return FrozenList(
        part for part in loaded.entries if not given or part.path in given
    )


def declared_parts(
    shell: Shell, given: Sequence[str]
) -> FrozenList[Part] | None:
    found = read_parts(shell)
    return chosen(found, given) if found is not None else None


def pinned(mode: Mode, shell: Shell) -> Pins | None:
    try:
        return read_pins(shell.home)
    except InvalidInputError as error:
        complain((f"checks {mode}: {error}",))
        return None


def every(shell: Shell, mode: Mode, given: Sequence[str]) -> int:
    parts = declared_parts(shell, given)
    return all_checked(shell, mode, parts) if parts is not None else 2


def part_checked(
    mode: Mode, stage: Stage, pins: Pins, part: Part, shell: Shell
) -> int:
    selection = Selection(mode, part.checks or None, stage)
    return checked(part, selection, shell, pins)


def tasks_of(
    mode: Mode, stage: Stage, pins: Pins, parts: Sequence[Part]
) -> FrozenList[tuple[str, Task]]:
    return FrozenList(
        (part.path, partial(part_checked, mode, stage, pins, part))
        for part in parts
    )


def stage_checked(
    mode: Mode, stage: Stage, parts: Sequence[Part], shell: Shell, pins: Pins
) -> FrozenOrderedDict[str, int]:
    others = FrozenList(part for part in parts if part.path != ROOT)
    roots = FrozenList(part for part in parts if part.path == ROOT)
    statuses = FrozenOrderedDict(
        done
        for group in (others, roots)
        for done in concurrently(
            tasks_of(mode, stage, pins, group), shell
        ).items()
    )
    return FrozenOrderedDict(
        (part.path, required(statuses, part.path)) for part in parts
    )


def staged(
    mode: Mode, parts: Sequence[Part], shell: Shell, pins: Pins
) -> FrozenOrderedDict[str, int]:
    return stages_checked(mode, required(STAGES, mode), parts, shell, pins)


def stages_checked(
    mode: Mode,
    stages: Sequence[Stage],
    parts: Sequence[Part],
    shell: Shell,
    pins: Pins,
) -> FrozenOrderedDict[str, int]:
    match stages:
        case [stage, *later]:
            statuses = stage_checked(mode, stage, parts, shell, pins)
            if any(statuses.values()) or not later:
                return statuses
            return stages_checked(mode, later, parts, shell, pins)
        case _:
            return FrozenOrderedDict[str, int]()


def concluded(
    mode: Mode,
    parts: Sequence[Part],
    shell: Shell,
    pins: Pins,
    failed: Failure | None,
) -> int:
    placed = replace(shell, unfetched=failed)
    warmed(str(shell.home))
    statuses = staged(mode, parts, placed, pins)
    complain(failures(mode, statuses))
    return max(statuses.values(), default=0)


def all_checked(shell: Shell, mode: Mode, parts: Sequence[Part]) -> int:
    pins = pinned(mode, shell)
    if pins is None:
        return 2
    environment = shell.environment | selected(pins)
    placed = replace(shell, environment=environment)
    remote = Remote(shell.folder, mode, environment, shell.tools, shell.tell)
    return synced(remote, partial(concluded, mode, parts, placed, pins))


def parser() -> ArgumentParser:
    found = ArgumentParser(
        prog="checks",
        description=f"Run or verify the checks of the parts in {SUITES}.",
        allow_abbrev=False,
    )
    commands = found.add_subparsers(dest="command", required=True)
    running = commands.add_parser(
        "run",
        help="run every check without a pass, record the passes and push them",
    )
    _ = running.add_argument(
        "parts", nargs="*", metavar="PART", help="the parts to run, all if none"
    )
    _ = commands.add_parser(
        "verify", help="run nothing; fail naming each check without a pass"
    )
    return found


@final
@dataclass(frozen=True, slots=True)
class Commanded:
    command: Mode
    parts: Sequence[str] = ()


def commanded(shell: Shell, given: Sequence[str]) -> int:
    parsed = vars(parser().parse_args(given))
    command = valid(decode_json(dumps(parsed), Commanded))
    return every(shell, command.command, command.parts)


def main() -> int:
    _, *given = sys.argv
    shell = Shell(
        folder=str(Path.cwd()),
        environment=FrozenOrderedDict(os.environ),
        tools=SUBPROCESSES,
        home=standards(),
        languages=languages(),
        clock=monotonic,
        write=told,
        tell=sys.stderr.write,
    )
    return commanded(shell, given)
