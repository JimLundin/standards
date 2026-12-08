import os
from dataclasses import dataclass, field
from functools import partial
from itertools import count
from pathlib import Path
lazy from collections.abc import Callable, Mapping, Sequence

import pygit2
import pytest
from checks.base.git_index import project
from checks.base.values import Finding, Verdict
from checks.plan.declaration import Command, Unit
from checks.plan.results import RunResult, UnitResult
from checks.plan.selection import Selection
from checks.plan.units import digest
from checks.runtime import notes
from checks.runtime.git import repository
from checks.runtime.markup import decode_xml
from checks.runtime.package import Package, Run
from checks.runtime.runner import Host, run
from ordered.types import FrozenList, FrozenOrderedDict
from standards_testkit.helpers import decode_json
lazy from checks.base.sides import Language
lazy from checks.plan.declaration import Context
lazy from checks.plan.tools import Tool

from standards_rust.gates.rust import read_metadata
from standards_rust.rules.attribution import Evidence, passed
from tests.test_attribution import METADATA

SELECTED = ("proto", "client", "home", "app")


NEXTEST = (
    '<testsuites name="nextest-run">'
    '<testsuite name="proto"><testcase name="tests::round_trip"/></testsuite>'
    '<testsuite name="client::wire"><testcase name="tests::encodes">'
    '<failure message="no"/></testcase></testsuite>'
    '<testsuite name="home"><testcase name="tests::waits">'
    '<error message="no"/></testcase></testsuite>'
    '<testsuite name="app"><testcase name="tests::flaky">'
    '<flakyFailure message="no"/></testcase></testsuite>'
    "</testsuites>"
)


PINS = FrozenOrderedDict({"PYTHON": "3.15.2", "NODE": "26.13.1"})


ABSENT = "no-such-program-of-checks"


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
    def tools(_: str, /) -> FrozenList[Tool]:
        return FrozenList()

    @staticmethod
    def unready(_: str, _pins: Mapping[str, str], /) -> None:
        return None

    def toolchain(self, context: Context) -> str:
        return f"{self.chain} with {len(context.pins)} pins"

    def packages(self, context: Context) -> FrozenOrderedDict[str, str]:
        files = project(context.snapshot) if context.snapshot else ()
        return FrozenOrderedDict(
            (
                name,
                digest(
                    FrozenList(
                        f"{entry.blob} {entry.path}"
                        for entry in files
                        if entry.path.startswith(f"{name}/")
                    )
                ),
            )
            for name in self.folders
        )

    def generated(self, _: Context, /) -> str | None:
        return self.inputs

    def units(self, context: Context, /) -> FrozenList[Unit]:
        return self.declared + FrozenList(make(context) for make in self.made)


@dataclass(frozen=True, slots=True)
class Told:
    units: FrozenList[UnitResult]
    run: RunResult
    status: int
    stderr: str

    def statuses(self) -> FrozenList[tuple[str, str, str]]:
        return FrozenList(
            (told.unit, told.scope, told.status) for told in self.units
        )


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(text, encoding="utf-8")


def read(path: Path | str | None) -> str:
    return Path(path or "").read_text(encoding="utf-8")


def appended(path: Path, text: str) -> None:
    with path.open("a", encoding="utf-8") as output:
        _ = output.write(text)


def fake_runner(command: Command, log: str) -> int:
    program, *arguments = command.argv
    first, *_ = command.env.get("PATH", "").split(os.pathsep)
    extra = command.env.get("EXTRA", "")
    write(Path(log), f"{' '.join(command.argv)}\n{first}\n{extra}\n")
    appended(Path(log).parent / "calls", f"{program}\n")
    for path in arguments if program == "edit" else ():
        appended(Path(command.cwd, path), "# edited\n")
    return 1 if program == "fail" else 0


def installed(program: str, _: object) -> bool:
    return program != ABSENT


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


@pytest.fixture
def work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    empty = tmp_path / "gitconfig"
    write(empty, "")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.delenv("GIT_CONFIG_COUNT", raising=False)
    monkeypatch.setenv("STANDARDS_CACHE", str(tmp_path / "cache"))
    for folder in ("home", "project"):
        _ = pygit2.init_repository(str(tmp_path / folder))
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
        selection=selection or Selection("commit"),
        project=str(work / "project"),
        home=str(work / "home"),
        pins=PINS,
        logs=str(work / "logs"),
    )


def gone(path: Path) -> str:
    text = read(path) if path.exists() else ""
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


def recorded(work: Path) -> FrozenOrderedDict[str, str]:
    repo = repository(str(work / "project"))
    assert repo is not None
    return FrozenOrderedDict(
        (key, repo.lookup_note(key, notes.REF).message.strip())
        for key in notes.lookup(repo) or ()
    )


def batch(check: str, step: Callable[..., Verdict], *packages: str) -> Unit:
    return Unit(
        check, "commit", "packages", step, packages=FrozenList(packages)
    )


def nextest(_: Context, selected: FrozenList[str]) -> Verdict:
    credited = passed(
        "test",
        "1",
        Evidence(tests=decode_xml(NEXTEST)),
        selected,
        read_metadata(METADATA),
    )
    finding = Finding("test", "client::wire tests::encodes failed")
    return Verdict(
        "failed", "2 tests failed", "fix them", FrozenList((finding,)), credited
    )


def test_a_failed_batch_credits_the_packages_attribution_clears(
    work: Path,
) -> None:
    gate = FakeGate(
        FrozenList((batch("test", nextest),)), "rust", FrozenList(SELECTED)
    )
    found = gated(work, gate)
    assert found.statuses() == (
        ("test", "proto", "passed"),
        ("test", "client", "failed"),
        ("test", "home", "failed"),
        ("test", "app", "passed"),
    )
    proto, client, _, app = found.units
    assert not proto.findings
    assert (proto.reason, proto.fix) == (None, None)
    assert (client.reason, client.fix) == ("2 tests failed", "fix them")
    assert tuple(client.findings) == (
        Finding("test", "client::wire tests::encodes failed"),
    )
    assert recorded(work) == {
        proto.key: "rust test proto",
        app.key: "rust test app",
    }
    assert (found.status, found.run.status) == (1, "failed")
    again = gated(work, gate, Selection("commit", "verify"))
    assert again.statuses() == (
        ("test", "proto", "recorded"),
        ("test", "client", "unproven"),
        ("test", "home", "unproven"),
        ("test", "app", "recorded"),
    )
