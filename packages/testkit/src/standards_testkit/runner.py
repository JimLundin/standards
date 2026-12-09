import os
from dataclasses import dataclass, field
from functools import partial
from itertools import count
from pathlib import Path
from typing import final
lazy from collections.abc import Callable, Mapping, Sequence

import pygit2
from checks.plan.declaration import Command, Unit
from checks.plan.results import RunResult, UnitResult
from checks.runtime import notes
from checks.runtime.package import Package, Run
from checks.runtime.runner import Host, run
from ordered.types import FrozenList, FrozenOrderedDict
lazy import pytest
lazy from checks.base.sides import Language
lazy from checks.base.values import Verdict
lazy from checks.plan.declaration import Context
lazy from checks.plan.selection import Selection
lazy from checks.plan.tools import Tool

from standards_testkit.fakes import (
    PINS,
    Told,
    chosen,
    digests,
    edited,
    installed,
    keys_of,
    path_of,
)
from standards_testkit.helpers import decode_json
from standards_testkit.worktrees import held


@final
@dataclass(frozen=True, slots=True)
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
    def tools(_standards: str, _project: str, /) -> FrozenList[Tool]:
        return FrozenList()

    @staticmethod
    def unready(_: str, _pins: Mapping[str, str], /) -> None:
        return None

    def toolchain(self, context: Context) -> str:
        return f"{self.chain} with {len(context.pins)} pins"

    def packages(self, context: Context) -> FrozenOrderedDict[str, str]:
        return digests(context.snapshot, self.folders)

    def generated(self, _: Context, /) -> str | None:
        return self.inputs

    def units(self, context: Context, /) -> FrozenList[Unit]:
        return self.declared + FrozenList(make(context) for make in self.made)


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(text, encoding="utf-8")


def read(path: Path | str | None) -> str:
    return Path(path_of(path)).read_text(encoding="utf-8")


def appended(path: Path, text: str) -> None:
    with path.open("a", encoding="utf-8") as output:
        _ = output.write(text)


def fake_runner(command: Command, log: str) -> int:
    program, *_ = command.argv
    first, *_ = command.env.get("PATH", "").split(os.pathsep)
    extra = command.env.get("EXTRA", "")
    write(Path(log), f"{' '.join(command.argv)}\n{first}\n{extra}\n")
    appended(Path(log).parent / "calls", f"{program}\n")
    for path in edited(command.argv):
        appended(Path(command.cwd, path), "# edited\n")
    return int(program == "fail")


def host(tmp_path: Path, ceiling: int = 3600, **environment: str) -> Host:
    ticks = count()
    return Host(
        environment=FrozenOrderedDict({"PATH": "/usr/bin", **environment}),
        interpreter="/pinned/bin",
        clock=lambda: float(next(ticks)),
        present=installed,
        execute=fake_runner,
        write=partial(appended, tmp_path / "stdout"),
        tell=partial(appended, tmp_path / "stderr"),
        ceiling=ceiling,
    )


def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    empty = tmp_path / "gitconfig"
    write(empty, "")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.delenv("GIT_CONFIG_COUNT", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    _ = pygit2.init_repository(str(tmp_path / "home"))
    _ = pygit2.init_repository(str(tmp_path / "project"))
    write(tmp_path / "home/tools.env", "PYTHON=3.15.2\n")
    write(tmp_path / "project/app.py", "VALUE = 1\n")
    write(tmp_path / "project/a/lib.py", "A = 1\n")
    write(tmp_path / "project/b/lib.py", "B = 1\n")
    (tmp_path / "logs").mkdir()
    return tmp_path


def packaged(gate: FakeGate) -> Package:
    return Package(
        gate.language,
        gate.tools,
        gate.units,
        gate.toolchain,
        gate.packages,
        gate.generated,
        gate.unready,
    )


def started(
    work: Path, gate: FakeGate, selection: Selection | None = None
) -> Run:
    return Run(
        package=packaged(gate),
        selection=chosen(selection),
        project=str(work / "project"),
        home=str(work / "home"),
        pins=PINS,
        logs=str(work / "logs"),
    )


def gone(path: Path) -> str:
    text = held(path)
    path.unlink(missing_ok=True)
    return text


def told(work: Path, status: int) -> Told:
    *units, last = gone(work / "stdout").splitlines()
    return Told(
        FrozenList(decode_json(line, UnitResult) for line in units),
        decode_json(last, RunResult),
        status,
        gone(work / "stderr"),
    )


def gated(
    work: Path,
    gate: FakeGate | Sequence[Unit],
    selection: Selection | None = None,
    ceiling: int = 3600,
    **environment: str,
) -> Told:
    given = gate if isinstance(gate, FakeGate) else FakeGate(FrozenList(gate))
    ran = host(work, ceiling, **environment)
    status = run(started(work, given, selection), ran)
    return told(work, status)


def calls(work: Path) -> FrozenList[str]:
    return FrozenList(gone(work / "logs/calls").splitlines())


def recorded(work: Path) -> FrozenOrderedDict[str, str]:
    repo = pygit2.Repository(str(work / "project"))
    return FrozenOrderedDict(
        (key, repo.lookup_note(key, notes.REF).message.strip())
        for key in keys_of(notes.lookup(repo))
    )


def batch(check: str, step: Callable[..., Verdict], *packages: str) -> Unit:
    return Unit(check, "packages", step, packages=FrozenList(packages))
