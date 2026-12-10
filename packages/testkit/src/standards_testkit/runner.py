from dataclasses import field
from functools import partial
from itertools import count
from os import pathsep
from pathlib import Path
from typing import Unpack, final
lazy from collections.abc import Callable, Mapping, Sequence

import pygit2
from checks.plan.declaration import Finished, Invocation, Step, Tools, Unit
from checks.plan.results import RunResult, UnitLine
from checks.runtime import notes
from checks.runtime.package import Package, Run
from checks.runtime.process import SUBPROCESSES
from checks.runtime.runner import Host, Remote, run, synced
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.records import record
from standards_runtime.results import Ok, Result
lazy from checks.base.schema import Malformed
lazy from checks.base.sides import Language
lazy from checks.plan.declaration import Context
lazy from checks.plan.selection import Selection
lazy from checks.plan.tools import Tool
lazy from checks.runtime.package import Pinned, Project

from standards_testkit.fakes import (
    Told,
    chosen,
    digests,
    edited,
    installed,
    keys_of,
    path_of,
)
from standards_testkit.helpers import NO_ENVIRONMENT, PINS, decode_json
from standards_testkit.worktrees import held


@final
@record
class FakeGate:
    declared: FrozenList[Unit]
    language: Language = "python"
    folders: FrozenList[str] = field(default_factory=FrozenList)
    inputs: str | None = ""
    chain: str = "toolchain"
    made: FrozenList[Callable[[Context], Unit]] = field(
        default_factory=FrozenList
    )

    @staticmethod
    def tools(
        _standards: str, /, **_: Unpack[Project]
    ) -> Result[FrozenList[Tool], Malformed]:
        return Ok(value=FrozenList())

    @staticmethod
    def unready(_standards: str, /, **_: Unpack[Pinned]) -> None:
        return None

    def toolchain(self, context: Context) -> str:
        return f"{self.chain} with {len(context.pins.versions())} pins"

    def packages(self, context: Context) -> FrozenOrderedDict[str, str]:
        return digests(context.snapshot, folders=self.folders)

    def generated(self, _: Context, /) -> str | None:
        return self.inputs

    def units(self, context: Context, /) -> FrozenList[Unit]:
        return self.declared + FrozenList(make(context) for make in self.made)


def write(path: Path, *, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(text, encoding="utf-8")


def read(path: Path | str | None) -> str:
    return Path(path_of(path)).read_text(encoding="utf-8")


def appended(text: str, *, path: Path) -> None:
    with path.open("a", encoding="utf-8") as output:
        _ = output.write(text)


def fake_run(invocation: Invocation, *, logs: Path) -> Finished:
    program, *_ = invocation.argv
    first, *_ = invocation.env.get("PATH", "").split(pathsep)
    extra = invocation.env.get("EXTRA", "")
    appended(f"{program}\n", path=logs / "calls")
    for path in edited(invocation.argv):
        appended("# edited\n", path=Path(invocation.cwd, path))
    printed = f"{' '.join(invocation.argv)}\n{first}\n{extra}\n"
    return Finished(status=int(program == "fail"), stdout=printed.encode())


def fake_tools(logs: Path) -> Tools:
    return Tools(run=partial(fake_run, logs=logs), locate=installed)


def host(tmp_path: Path, *, ceiling: int = 3600) -> Host:
    ticks = count()
    return Host(
        interpreter="/pinned/bin",
        clock=lambda: float(next(ticks)),
        write=partial(appended, path=tmp_path / "stdout"),
        tell=partial(appended, path=tmp_path / "stderr"),
        ceiling=ceiling,
    )


def checkout(tmp_path: Path) -> Path:
    _ = pygit2.init_repository(str(tmp_path / "home"))
    _ = pygit2.init_repository(str(tmp_path / "project"))
    write(tmp_path / "home/tools.env", text="PYTHON=3.15.2\n")
    write(tmp_path / "project/app.py", text="VALUE = 1\n")
    write(tmp_path / "project/a/lib.py", text="A = 1\n")
    write(tmp_path / "project/b/lib.py", text="B = 1\n")
    (tmp_path / "logs").mkdir()
    return tmp_path


def packaged(gate: FakeGate) -> Package:
    return Package(
        language=gate.language,
        tools=gate.tools,
        units=gate.units,
        toolchain=gate.toolchain,
        packages=gate.packages,
        generated=gate.generated,
        unready=gate.unready,
    )


def loadable(gate: FakeGate) -> Result[Package, Malformed]:
    return Ok(value=packaged(gate))


def started(
    work: Path,
    *,
    gate: FakeGate,
    selection: Selection | None = None,
    environment: Mapping[str, str] = NO_ENVIRONMENT,
) -> Run:
    return Run(
        package=packaged(gate),
        selection=chosen(selection),
        project=str(work / "project"),
        home=str(work / "home"),
        pins=PINS,
        logs=str(work / "logs"),
        tools=fake_tools(work / "logs"),
        environment=FrozenOrderedDict({
            "PATH": "/usr/bin",
            "XDG_CACHE_HOME": str(work / "cache"),
            **environment,
        }),
    )


def gone(path: Path) -> str:
    text = held(path)
    path.unlink(missing_ok=True)
    return text


def told(work: Path, *, status: int) -> Told:
    *units, last = gone(work / "stdout").splitlines()
    return Told(
        units=FrozenList(decode_json(line, schema=UnitLine) for line in units),
        run=decode_json(last, schema=RunResult),
        status=status,
        stderr=gone(work / "stderr"),
    )


def gated(
    work: Path,
    *,
    gate: FakeGate | Sequence[Unit],
    selection: Selection | None = None,
    ceiling: int = 3600,
    environment: Mapping[str, str] = NO_ENVIRONMENT,
) -> Told:
    given = (
        gate
        if isinstance(gate, FakeGate)
        else FakeGate(declared=FrozenList(gate))
    )
    begun = started(
        work, gate=given, selection=selection, environment=environment
    )
    status = synced_run(begun, kept=host(work, ceiling=ceiling))
    return told(work, status=status)


def synced_run(begun: Run, *, kept: Host) -> int:
    remote = Remote(
        folder=begun.project,
        mode=begun.selection.mode,
        environment=begun.environment,
        tools=SUBPROCESSES,
        tell=kept.tell,
    )
    return synced(remote, launch=partial(run, begun, host=kept))


def calls(work: Path) -> FrozenList[str]:
    return FrozenList(gone(work / "logs/calls").splitlines())


def recorded(work: Path) -> FrozenOrderedDict[str, str]:
    repo = pygit2.Repository(str(work / "project"))
    return FrozenOrderedDict(
        (key, repo.lookup_note(key, notes.REF).message.strip())
        for key in keys_of(notes.lookup(repo))
    )


def batch(check: str, *packages: str, step: Step) -> Unit:
    return Unit(
        check=check, scope="packages", run=step, packages=FrozenList(packages)
    )
