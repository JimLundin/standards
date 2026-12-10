import os
import sys
from argparse import ArgumentParser
from dataclasses import replace
from functools import partial
from importlib.metadata import entry_points
from json import dumps
from pathlib import Path
from tempfile import mkdtemp
from time import monotonic
from typing import Final, Literal, Protocol, final
lazy from collections.abc import Callable, Sequence

from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.records import record
from standards_runtime.results import Err, Ok, Result

from checks.base.schema import Malformed
from checks.base.values import Passed, reason_of, status_name
from checks.plan.parts import PartDocument, failures
from checks.plan.parts import load as load_parts
from checks.plan.selection import Selection, stages_of
from checks.plan.suites import SUITES
from checks.runtime.decoder import decode_json, decode_toml, optional
from checks.runtime.fixing import fixes
from checks.runtime.forks import UNFINISHED, concurrently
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
lazy from checks.base.pins import Pins
lazy from checks.plan.parts import Part, Parts
lazy from checks.plan.selection import Mode, Stage
lazy from checks.runtime.fixing import Fixed
lazy from checks.runtime.forks import Task
lazy from checks.runtime.notes import Failure

type Verb = Literal["run", "verify", "fix"]

LANGUAGES: Final = "standards.languages"
ROOT: Final = "."


class EntryPoint(Protocol):
    @property
    def value(self) -> str: ...

    def load(self) -> object: ...


def declared(found: object, *, source: str) -> Result[Package, Malformed]:
    if isinstance(found, Package):
        return Ok(value=found)
    message = f"{source} is no language package; fix: register a Package under {LANGUAGES}"
    return Err(error=Malformed(message=message))


def loaded(point: EntryPoint) -> Result[Package, Malformed]:
    return declared(point.load(), source=point.value)


def languages() -> FrozenOrderedDict[
    str, Callable[[], Result[Package, Malformed]]
]:
    points = sorted(entry_points(group=LANGUAGES), key=lambda found: found.name)
    return FrozenOrderedDict(
        (point.name, partial(loaded, point)) for point in points
    )


def told(text: str) -> None:
    _ = sys.stdout.write(text)
    _ = sys.stdout.flush()


def complain(lines: Sequence[str]) -> None:
    _ = sys.stderr.write("".join(f"{line}\n" for line in lines))


def host(shell: Shell, *, pins: Pins) -> Host:
    return Host(
        interpreter=interpreter(shell, pins=pins),
        clock=shell.clock,
        write=shell.write,
        tell=shell.tell,
    )


def unready(
    found: Package, *, shell: Shell, pins: Pins, project: str
) -> str | None:
    home = shell.home
    declared = found.tools(home.as_posix(), project=project)
    if isinstance(declared, Err):
        return declared.error.message
    tools = FrozenList((*RUNTIME, *declared.value))
    return unpinned(
        replace(shell, folder=project), tools=tools, pins=pins, home=home
    ) or found.unready(home.as_posix(), pins=pins)


def blocked(
    found: Package, *, part: Part, mode: Mode, shell: Shell, pins: Pins
) -> bool:
    project = str(Path(shell.folder, part.path))
    message = (
        unready(found, shell=shell, pins=pins, project=project)
        if mode == "run"
        else None
    )
    if message is not None:
        _ = shell.tell(f"{part.path}: {message}\n")
    return message is not None


def started_run(
    found: Package,
    *,
    part: Part,
    selection: Selection,
    shell: Shell,
    pins: Pins,
) -> Run:
    return Run(
        package=found,
        selection=selection,
        project=str(Path(shell.folder, part.path).resolve()),
        home=str(shell.home),
        pins=pins,
        logs=mkdtemp(),
        tools=shell.tools,
        environment=shell.environment,
    )


def launched(
    found: Package,
    *,
    part: Part,
    selection: Selection,
    shell: Shell,
    pins: Pins,
) -> int:
    if blocked(found, part=part, mode=selection.mode, shell=shell, pins=pins):
        return 2
    started = started_run(
        found, part=part, selection=selection, shell=shell, pins=pins
    )
    return run_part(
        started, host=host(shell, pins=pins), unfetched=shell.unfetched
    )


def package_at(part: Part, *, shell: Shell) -> Package | None:
    match shell.languages.get(part.language):
        case None:
            _ = shell.tell(
                f"{part.path}: no language package {part.language}\n"
            )
            return None
        case load:
            found = load()
            if isinstance(found, Err):
                _ = shell.tell(f"{part.path}: {found.error.message}\n")
                return None
            return found.value


def checked(
    part: Part, *, selection: Selection, shell: Shell, pins: Pins
) -> int:
    found = package_at(part, shell=shell)
    if found is None:
        return 2
    return launched(
        found, part=part, selection=selection, shell=shell, pins=pins
    )


def fix_lines(part: Part, *, done: Fixed) -> FrozenList[str]:
    status = done.verdict.status
    reason = reason_of(status)
    stated = (reason.text, reason.fix) if reason is not None else ()
    told = "; ".join(text for text in (*stated, done.log) if text)
    return FrozenList((
        *(f"{part.path}: {done.check} changed {path}" for path in done.changed),
        *(
            ()
            if isinstance(status, Passed)
            else (f"{part.path}: {done.check} {status_name(status)}: {told}",)
        ),
    ))


def part_fixed(part: Part, *, shell: Shell, pins: Pins) -> int:
    found = package_at(part, shell=shell)
    if found is None or blocked(
        found, part=part, mode="run", shell=shell, pins=pins
    ):
        return 2
    selection = Selection(mode="run", checks=part.checks or None)
    started = started_run(
        found, part=part, selection=selection, shell=shell, pins=pins
    )
    done = fixes(started, host=host(shell, pins=pins))
    for line in (line for each in done for line in fix_lines(part, done=each)):
        _ = shell.write(f"{line}\n")
    return max(
        (int(not isinstance(each.verdict.status, Passed)) for each in done),
        default=0,
    )


def fixed(shell: Shell, *, given: Sequence[str]) -> int:
    parts = declared_parts(shell, given=given)
    if parts is None:
        return 2
    pins = pinned("fix", shell=shell)
    if pins is None:
        return 2
    placed = replace(shell, environment=shell.environment | selected(pins))
    others = FrozenList(part for part in parts if part.path != ROOT)
    roots = FrozenList(part for part in parts if part.path == ROOT)
    return max(
        (
            part_fixed(part, shell=placed, pins=pins)
            for part in (*others, *roots)
        ),
        default=0,
    )


def read_parts(shell: Shell) -> Parts | None:
    path = Path(shell.folder, SUITES)
    text = path.read_text(encoding="utf-8") if path.is_file() else None
    found = load_parts(
        optional(decode_toml, text=text, schema=PartDocument),
        languages=FrozenList(shell.languages),
    )
    if found.problems:
        complain(found.problems)
        return None
    return found


def chosen(loaded: Parts, *, given: Sequence[str]) -> FrozenList[Part] | None:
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
    shell: Shell, *, given: Sequence[str]
) -> FrozenList[Part] | None:
    found = read_parts(shell)
    return chosen(found, given=given) if found is not None else None


def pinned(verb: Verb, *, shell: Shell) -> Pins | None:
    found = read_pins(shell.home)
    if isinstance(found, Err):
        complain((f"checks {verb}: {found.error.message}",))
        return None
    return found.value


def every(shell: Shell, *, mode: Mode, given: Sequence[str]) -> int:
    parts = declared_parts(shell, given=given)
    return (
        all_checked(shell, mode=mode, parts=parts) if parts is not None else 2
    )


def part_checked(
    shell: Shell, *, mode: Mode, stage: Stage, pins: Pins, part: Part
) -> int:
    selection = Selection(mode=mode, checks=part.checks or None, stage=stage)
    return checked(part, selection=selection, shell=shell, pins=pins)


def tasks_of(
    mode: Mode, *, stage: Stage, pins: Pins, parts: Sequence[Part]
) -> FrozenList[tuple[str, Task]]:
    return FrozenList(
        (
            part.path,
            partial(part_checked, mode=mode, stage=stage, pins=pins, part=part),
        )
        for part in parts
    )


def stage_checked(
    mode: Mode, *, stage: Stage, parts: Sequence[Part], shell: Shell, pins: Pins
) -> FrozenOrderedDict[str, int]:
    others = FrozenList(part for part in parts if part.path != ROOT)
    roots = FrozenList(part for part in parts if part.path == ROOT)
    statuses = FrozenOrderedDict(
        done
        for group in (others, roots)
        for done in concurrently(
            tasks_of(mode, stage=stage, pins=pins, parts=group), shell=shell
        ).items()
    )
    return FrozenOrderedDict(
        (part.path, statuses.get(part.path, UNFINISHED)) for part in parts
    )


def staged(
    mode: Mode, *, parts: Sequence[Part], shell: Shell, pins: Pins
) -> FrozenOrderedDict[str, int]:
    return stages_checked(
        mode, stages=stages_of(mode), parts=parts, shell=shell, pins=pins
    )


def stages_checked(
    mode: Mode,
    *,
    stages: Sequence[Stage],
    parts: Sequence[Part],
    shell: Shell,
    pins: Pins,
) -> FrozenOrderedDict[str, int]:
    match stages:
        case [stage, *later]:
            statuses = stage_checked(
                mode, stage=stage, parts=parts, shell=shell, pins=pins
            )
            if any(statuses.values()) or not later:
                return statuses
            return stages_checked(
                mode, stages=later, parts=parts, shell=shell, pins=pins
            )
        case _:
            return FrozenOrderedDict[str, int]()


def concluded(
    mode: Mode,
    *,
    parts: Sequence[Part],
    shell: Shell,
    pins: Pins,
    unfetched: Failure | None,
) -> int:
    placed = replace(shell, unfetched=unfetched)
    warmed(str(shell.home))
    statuses = staged(mode, parts=parts, shell=placed, pins=pins)
    complain(failures(mode, statuses=statuses))
    return max(statuses.values(), default=0)


def all_checked(shell: Shell, *, mode: Mode, parts: Sequence[Part]) -> int:
    pins = pinned(mode, shell=shell)
    if pins is None:
        return 2
    environment = shell.environment | selected(pins)
    placed = replace(shell, environment=environment)
    remote = Remote(
        folder=shell.folder,
        mode=mode,
        environment=environment,
        tools=shell.tools,
        tell=shell.tell,
    )
    return synced(
        remote,
        launch=partial(concluded, mode, parts=parts, shell=placed, pins=pins),
    )


def parser() -> ArgumentParser:
    found = ArgumentParser(
        prog="checks",
        description=f"Run, verify or fix the checks of the parts in {SUITES}.",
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
    fixing = commands.add_parser(
        "fix",
        help="write the fixes the checks declare and name each file changed",
    )
    _ = fixing.add_argument(
        "parts", nargs="*", metavar="PART", help="the parts to fix, all if none"
    )
    return found


@final
@record
class Commanded:
    command: Verb
    parts: Sequence[str] = ()


def commanded(shell: Shell, *, given: Sequence[str]) -> int:
    parsed = vars(parser().parse_args(given))
    command = decode_json(dumps(parsed), schema=Commanded)
    if isinstance(command, Err):
        complain((f"checks: {command.error.message}",))
        return 2
    match command.value.command:
        case "fix":
            return fixed(shell, given=command.value.parts)
        case mode:
            return every(shell, mode=mode, given=command.value.parts)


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
    return commanded(shell, given=given)
