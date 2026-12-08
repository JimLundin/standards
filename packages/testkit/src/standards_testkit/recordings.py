import os
from contextlib import ExitStack, chdir, redirect_stdout
from dataclasses import dataclass, field
from io import StringIO
from pathlib import Path
from unittest import mock
lazy from collections.abc import Callable, Mapping, Sequence

import pygit2
from checks import cli
from checks.base.schema import valid
from checks.plan.results import RunResult
from checks.runtime.decoder import decode_json
from checks.runtime.pins import read_pins
from ordered.types import FrozenList, FrozenOrderedDict

from standards_testkit.catalogued import NO_RECORDS, Recorded
from standards_testkit.helpers import STANDARDS
from standards_testkit.recorded import (
    LOGS,
    PROJECT,
    Recording,
    edited,
    encoded,
    named,
    portable,
    recording_of,
    stale_pins,
    untouched,
)
from standards_testkit.worktrees import tracked, write
lazy from standards_testkit.catalogued import Case

SUFFIX = ".json"
EDITS = (
    pygit2.enums.FileStatus.WT_MODIFIED
    | pygit2.enums.FileStatus.WT_DELETED
    | pygit2.enums.FileStatus.WT_TYPECHANGE
)

type Statuses = dict[str, int]
type Gate = Callable[[Path, str, str], str]
type Launch = Callable[..., int]


@dataclass(frozen=True, slots=True)
class Launcher:
    owner: object
    name: str
    launch: Launch


def unprepared(_: Path) -> None:
    return None


@dataclass(frozen=True, slots=True)
class Recorder:
    laid: Callable[[Case], Mapping[str, str]]
    folder: Path
    outputs: Mapping[str, Sequence[str]]
    launchers: Sequence[Launcher]
    tiers: Mapping[str, str] = field(
        default_factory=FrozenOrderedDict[str, str]
    )
    prepare: Callable[[Path], None] = unprepared


def decoded(text: str) -> Recording:
    return valid(decode_json(text, Recording))


def run_logs(output: str) -> str:
    (logs,) = (
        valid(decode_json(line, RunResult)).logs
        for line in output.splitlines()
        if line.endswith('"record":"run"}')
    )
    return logs


def outputs_of(recording: Recording) -> FrozenOrderedDict[str, Recorded]:
    return FrozenOrderedDict(
        (name, Recorded(output.text, output.status))
        for name, output in recording.outputs.items()
    )


def loaded(path: Path) -> Recording:
    return decoded(path.read_text(encoding="utf-8"))


def recorded(folder: Path, name: str) -> FrozenOrderedDict[str, Recorded]:
    found = (
        outputs_of(loaded(path)) for path in folder.glob(f"{name}{SUFFIX}")
    )
    return next(found, NO_RECORDS)


def stale(
    folder: Path, versions: Mapping[str, str], command: str
) -> FrozenList[str]:
    return FrozenList(
        message
        for path in sorted(folder.glob(f"*{SUFFIX}"))
        for message in stale_pins(path.name, loaded(path), versions, command)
    )


def watching(launch: Launch, statuses: Statuses) -> Launch:
    def launched(
        argv: Sequence[str], *arguments: object, **options: object
    ) -> int:
        status = launch(argv, *arguments, **options)
        statuses.update(dict.fromkeys(named((*argv, *arguments)), status))
        return status

    return launched


def gated(language: str) -> Gate:
    def gate(project: Path, tier: str, unit: str) -> str:
        printed = StringIO()
        flags = (f"--checks={unit}", "--no-cache", str(project))
        local = {"STANDARDS_LOCAL_TIERS": "1"}
        with (
            redirect_stdout(printed),
            chdir(Path.cwd()),
            mock.patch.dict(os.environ, local),
        ):
            _ = cli.gate((language, tier, *flags))
        return run_logs(printed.getvalue())

    return gate


def unchanged(project: Path) -> None:
    untouched(edited(pygit2.Repository(str(project)).status(), EDITS))


def logged(recorder: Recorder, logs: Path) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(
        (name, (logs / name).read_bytes().decode(errors="replace"))
        for name in recorder.outputs
        if (logs / name).is_file()
    )


def made(recorder: Recorder, case: Case, project: Path, gate: Gate) -> str:
    write(project, recorder.laid(case))
    _ = pygit2.init_repository(str(project))
    tracked(project)
    recorder.prepare(project)
    statuses: Statuses = {}
    tier = recorder.tiers.get(case.unit, "commit")
    with ExitStack() as stack:
        patches = FrozenList(
            mock.patch.object(
                launcher.owner,
                launcher.name,
                watching(launcher.launch, statuses),
            )
            for launcher in recorder.launchers
        )
        _ = FrozenList(stack.enter_context(patch) for patch in patches)
        logs = Path(gate(project, tier, case.unit))
    unchanged(project)
    places = FrozenOrderedDict({
        str(logs.resolve()): LOGS,
        str(logs): LOGS,
        str(project.resolve()): PROJECT,
        str(project): PROJECT,
    })
    texts = FrozenOrderedDict(
        (name, portable(text, places))
        for name, text in logged(recorder, logs).items()
    )
    versions = read_pins(STANDARDS).versions
    return encoded(recording_of(texts, statuses, recorder.outputs, versions))


def record(
    recorder: Recorder, cases: Sequence[Case], scratch: Path, gate: Gate
) -> FrozenList[str]:
    chosen = FrozenOrderedDict(
        (case.record, case) for case in cases if case.record
    )
    write(
        recorder.folder,
        {
            f"{name}{SUFFIX}": made(
                recorder, case, scratch / name / "project", gate
            )
            for name, case in chosen.items()
        },
    )
    return FrozenList(chosen)
