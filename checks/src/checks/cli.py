import json
import os
import sys
import tempfile
import time
from argparse import ArgumentParser
from contextlib import chdir
from dataclasses import dataclass
from importlib.metadata import entry_points
from pathlib import Path
from typing import Final, Protocol, final
lazy from collections.abc import Sequence

from ordered.types import FrozenList, FrozenOrderedDict

from checks.base.schema import InvalidInputError, valid
from checks.base.values import required
from checks.plan.parts import PartDocument, failures
from checks.plan.parts import load as load_parts
from checks.plan.selection import STAGES, Selection
from checks.plan.suites import SUITES
from checks.runtime import process
from checks.runtime.decoder import decode_json, decode_toml, optional
from checks.runtime.package import Package, Run
from checks.runtime.pins import (
    RUNTIME,
    interpreter,
    read_pins,
    selected,
    standards,
    unpinned,
)
from checks.runtime.runner import Host
from checks.runtime.runner import run as run_part
lazy from checks.plan.parts import Part, Parts
lazy from checks.plan.selection import Mode, Stage
lazy from checks.runtime.pins import Pins

LANGUAGES: Final = "standards.languages"


def languages() -> FrozenList[str]:
    return FrozenList(sorted(entry_points(group=LANGUAGES).names))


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


def package_of(language: str) -> Package:
    (point,) = entry_points(group=LANGUAGES, name=language)
    return loaded(point)


def told(text: str) -> None:
    _ = sys.stdout.write(text)
    _ = sys.stdout.flush()


def complain(lines: Sequence[str]) -> None:
    _ = sys.stderr.write("".join(f"{line}\n" for line in lines))


def host(pins: Pins) -> Host:
    return Host(
        environment=FrozenOrderedDict(os.environ),
        interpreter=interpreter(pins),
        clock=time.monotonic,
        present=process.present,
        execute=process.logged,
        write=told,
        tell=sys.stderr.write,
    )


def unready(found: Package, home: Path, pins: Pins, project: str) -> str | None:
    tools = FrozenList((*RUNTIME, *found.tools(home.as_posix(), project)))
    return unpinned(tools, pins, home) or found.unready(
        home.as_posix(), pins.versions
    )


def blocked(
    found: Package, part: Part, mode: Mode, home: Path, pins: Pins
) -> bool:
    project = str(Path.cwd())
    message = unready(found, home, pins, project) if mode == "run" else None
    if message is not None:
        complain((f"{part.path}: {message}",))
    return message is not None


def launched(
    found: Package, part: Part, selection: Selection, home: Path, pins: Pins
) -> int:
    with chdir(part.path):
        if blocked(found, part, selection.mode, home, pins):
            return 2
        started = Run(
            package=found,
            selection=selection,
            project=str(Path.cwd()),
            home=str(home),
            pins=pins.versions,
            logs=tempfile.mkdtemp(),
        )
        return run_part(started, host(pins))


def checked(part: Part, selection: Selection, home: Path, pins: Pins) -> int:
    try:
        found = package_of(part.language)
    except InvalidInputError as error:
        complain((f"{part.path}: {error}",))
        return 2
    return launched(found, part, selection, home, pins)


def read_parts() -> Parts | None:
    path = Path(SUITES)
    text = path.read_text(encoding="utf-8") if path.is_file() else None
    loaded = load_parts(optional(decode_toml, text, PartDocument), languages())
    if loaded.problems:
        complain(loaded.problems)
        return None
    return loaded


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


def declared_parts(given: Sequence[str]) -> FrozenList[Part] | None:
    loaded = read_parts()
    return chosen(loaded, given) if loaded is not None else None


def pinned(mode: Mode, home: Path) -> Pins | None:
    try:
        return read_pins(home)
    except InvalidInputError as error:
        complain((f"checks {mode}: {error}",))
        return None


def every(mode: Mode, given: Sequence[str]) -> int:
    parts = declared_parts(given)
    return all_checked(mode, parts) if parts is not None else 2


def stage_checked(
    mode: Mode, stage: Stage, parts: Sequence[Part], home: Path, pins: Pins
) -> FrozenOrderedDict[str, int]:
    return FrozenOrderedDict(
        (
            part.path,
            checked(
                part, Selection(mode, part.checks or None, stage), home, pins
            ),
        )
        for part in parts
    )


def staged(
    mode: Mode, parts: Sequence[Part], home: Path, pins: Pins
) -> FrozenOrderedDict[str, int]:
    statuses = FrozenOrderedDict[str, int]()
    for stage in required(STAGES, mode):
        statuses = stage_checked(mode, stage, parts, home, pins)
        if any(statuses.values()):
            break
    return statuses


def all_checked(mode: Mode, parts: Sequence[Part]) -> int:
    home = standards()
    pins = pinned(mode, home)
    if pins is None:
        return 2
    os.environ.update(selected(pins))
    statuses = staged(mode, parts, home, pins)
    complain(failures(mode, statuses))
    return max(statuses.values(), default=0)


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


def main() -> int:
    _, *given = sys.argv
    parsed = vars(parser().parse_args(given))
    commanded = valid(decode_json(json.dumps(parsed), Commanded))
    return every(commanded.command, commanded.parts)
