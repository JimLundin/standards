from os import pathsep
from typing import Final
lazy from collections.abc import Sequence
lazy from pathlib import Path

import pygit2
import pytest
from checks.base.git_index import project
from checks.base.schema import EMPTY_MAPPING
from checks.base.values import Passed, Verdict
from checks.plan.declaration import Command, Context, Finished, Invocation, Unit
from checks.plan.selection import Selection
from checks.plan.units import digest
from checks.runtime.git import worktree
from standards_runtime.collections import FrozenList, FrozenOrderedDict

from standards_testkit.fakes import ABSENT, PASS, installed, unit
from standards_testkit.helpers import NO_REPOSITORY, PINS, ok
from standards_testkit.runner import (
    FakeGate,
    appended,
    batch,
    calls,
    checkout,
    fake_tools,
    gated,
    gone,
    host,
    packaged,
    read,
    recorded,
    started,
    write,
)

FAIL: Final = Command(argv=FrozenList(("fail",)))


@pytest.fixture
def work(tmp_path: Path) -> Path:
    return checkout(tmp_path)


def given(work: Path) -> Context:
    return Context(
        project=str(work / "project"),
        standards=str(work / "home"),
        pins=PINS,
        snapshot=worktree(str(work / "project")),
        logs=str(work / "logs"),
    )


def made(context: Context) -> Unit:
    return unit(f"made-{len(context.pins.versions())}")


def test_a_checkout_holds_a_home_and_a_project_beside_their_logs(
    work: Path, tmp_path: Path
) -> None:
    assert work == tmp_path
    for folder in ("home", "project"):
        assert pygit2.Repository(str(work / folder)).is_empty
    assert read(work / "home/tools.env") == "PYTHON=3.15.2\n"
    assert read(work / "project/app.py") == "VALUE = 1\n"
    assert read(work / "project/a/lib.py") == "A = 1\n"
    assert read(work / "project/b/lib.py") == "B = 1\n"
    assert (work / "logs").is_dir()


def test_a_fake_gate_declares_its_units_and_digests_its_folders(
    work: Path,
) -> None:
    gate = FakeGate(
        declared=FrozenList((unit("lint"),)),
        folders=FrozenList(("a", "b")),
        inputs=None,
        chain="chain",
        made=FrozenList((made,)),
    )
    context = given(work)
    assert ok(gate.tools("home", project="project")) == ()
    assert gate.unready("home", pins=PINS) is None
    assert gate.toolchain(context) == f"chain with {len(PINS.versions())} pins"
    assert gate.generated(context) is None
    assert not FakeGate(declared=FrozenList()).generated(context)
    assert (
        FakeGate(declared=FrozenList()).toolchain(context)
        == f"toolchain with {len(PINS.versions())} pins"
    )
    assert [found.check for found in gate.units(context)] == [
        "lint",
        f"made-{len(PINS.versions())}",
    ]
    files = project(ok(context.snapshot))
    assert gate.packages(context) == FrozenOrderedDict({
        name: digest(
            FrozenList(
                f"{entry.blob} {entry.path}"
                for entry in files
                if entry.path == f"{name}/lib.py"
            )
        )
        for name in ("a", "b")
    })
    bare = Context(
        project="/p",
        standards="/h",
        pins=PINS,
        snapshot=NO_REPOSITORY,
        logs="/l",
    )
    assert gate.packages(bare) == FrozenOrderedDict({
        "a": digest(()),
        "b": digest(()),
    })


def test_a_package_of_a_fake_gate_runs_its_language_on_it() -> None:
    gate = FakeGate(declared=FrozenList(), language="rust")
    package = packaged(gate)
    assert package.language == "rust"
    assert (package.tools, package.units, package.unready) == (
        gate.tools,
        gate.units,
        gate.unready,
    )
    assert (package.toolchain, package.packages, package.generated) == (
        gate.toolchain,
        gate.packages,
        gate.generated,
    )


def test_a_run_starts_on_the_checkout(work: Path) -> None:
    gate = FakeGate(declared=FrozenList())
    begun = started(work, gate=gate)
    assert begun.package == packaged(gate)
    assert begun.selection == Selection()
    assert (begun.project, begun.home) == (
        str(work / "project"),
        str(work / "home"),
    )
    assert (begun.pins, begun.logs) == (PINS, str(work / "logs"))
    assert begun.environment == FrozenOrderedDict({
        "PATH": "/usr/bin",
        "XDG_CACHE_HOME": str(work / "cache"),
    })
    chosen = Selection(mode="verify")
    assert (
        started(
            work,
            gate=gate,
            selection=chosen,
            environment=FrozenOrderedDict({"LANG": "sv"}),
        ).selection
        == chosen
    )
    assert (
        started(
            work, gate=gate, environment=FrozenOrderedDict({"LANG": "sv"})
        ).environment.get("LANG")
        == "sv"
    )


def invocation(work: Path, *argv: str, **env: str) -> Invocation:
    return Invocation(
        argv=FrozenList(argv),
        cwd=str(work / "project"),
        env=FrozenOrderedDict(env),
    )


def test_the_fake_tools_print_the_command_and_its_first_path(
    work: Path,
) -> None:
    tools = fake_tools(work / "logs")
    paths = f"/first{pathsep}/second"
    passed = invocation(work, "pass", "--quiet", PATH=paths, EXTRA="more")
    assert tools.run(passed) == Finished(
        status=0, stdout=b"pass --quiet\n/first\nmore\n"
    )
    assert tools.run(invocation(work, "fail")) == Finished(
        status=1, stdout=b"fail\n\n\n"
    )
    assert tools.run(invocation(work, "edit", "app.py")).status == 0
    assert read(work / "project/app.py") == "VALUE = 1\n# edited\n"
    assert calls(work) == ("pass", "fail", "edit")
    assert calls(work) == ()
    assert tools.locate is installed


def test_an_absent_program_is_the_only_one_not_installed() -> None:
    assert not installed(ABSENT, environment=EMPTY_MAPPING)
    assert installed("pass", environment=EMPTY_MAPPING)


def test_a_host_tells_on_a_ticking_clock(work: Path) -> None:
    ran = host(work, ceiling=7)
    assert ran.interpreter == "/pinned/bin"
    assert (ran.clock(), ran.clock()) == (0.0, 1.0)
    assert ran.ceiling == 7
    assert host(work).ceiling == 3600
    _ = ran.write("out\n")
    _ = ran.tell("err\n")
    assert gone(work / "stdout") == "out\n"
    assert gone(work / "stderr") == "err\n"
    assert not gone(work / "stdout")


def test_appending_keeps_what_the_file_held(tmp_path: Path) -> None:
    write(tmp_path / "a/b.txt", text="one\n")
    appended("two\n", path=tmp_path / "a/b.txt")
    assert read(tmp_path / "a/b.txt") == "one\ntwo\n"
    assert read(str(tmp_path / "a/b.txt")) == "one\ntwo\n"


def test_a_gated_run_tells_each_unit_and_records_the_passes(work: Path) -> None:
    found = gated(work, gate=(unit("lint"), unit("bad", command=FAIL)))
    assert found.statuses() == (("lint", ".", "passed"), ("bad", ".", "failed"))
    (lint,) = found.of("lint")
    assert lint.logged is not None
    assert lint.logged.log == str(work / "logs/lint.log")
    assert found.of("other") == ()
    assert (found.status, found.run.status) == (1, "failed")
    assert not found.stderr
    assert recorded(work) == FrozenOrderedDict({lint.key: "python lint ."})
    assert calls(work) == ("pass", "fail")
    assert not (work / "stdout").exists()


def test_a_gated_run_takes_a_gate_a_selection_and_the_environment(
    work: Path,
) -> None:
    gate = FakeGate(declared=FrozenList((unit("lint"),)), language="rust")
    found = gated(
        work,
        gate=gate,
        selection=Selection(),
        ceiling=3600,
        environment=FrozenOrderedDict({"EXTRA": "given"}),
    )
    assert found.statuses() == (("lint", ".", "passed"),)
    assert read(work / "logs/lint.log") == "pass\n/usr/bin\ngiven\n"
    (lint,) = found.units
    assert recorded(work) == FrozenOrderedDict({lint.key: "rust lint ."})
    again = gated(work, gate=gate, selection=Selection(mode="verify"))
    assert again.statuses() == (("lint", ".", "recorded"),)


def test_units_run_their_check_over_the_project() -> None:
    assert unit("lint") == Unit(check="lint", scope="project", run=PASS)
    assert unit("bad", command=FAIL).run == FAIL

    def step(_context: Context, **_: Sequence[str]) -> Verdict:
        return Verdict(status=Passed())

    assert batch("test", "a", "b", step=step) == Unit(
        check="test",
        scope="packages",
        run=step,
        packages=FrozenList(("a", "b")),
    )
