import os
lazy from pathlib import Path

import pygit2
import pytest
from checks.base.git_index import project
from checks.base.values import Verdict
from checks.plan.declaration import Command, Context, Unit
from checks.plan.selection import Selection
from checks.plan.units import digest
from checks.runtime.git import worktree
from ordered.types import FrozenList, FrozenOrderedDict

from standards_testkit.fakes import ABSENT, PASS, PINS, installed, unit
from standards_testkit.runner import (
    FakeGate,
    appended,
    batch,
    calls,
    checkout,
    fake_runner,
    gated,
    gone,
    host,
    packaged,
    read,
    recorded,
    started,
    write,
)

FAIL = Command(FrozenList(("fail",)))


@pytest.fixture
def work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return checkout(tmp_path, monkeypatch)


def given(work: Path) -> Context:
    return Context(
        str(work / "project"),
        str(work / "home"),
        PINS,
        worktree(str(work / "project")),
        str(work / "logs"),
    )


def made(context: Context) -> Unit:
    return unit(f"made-{len(context.pins)}")


def test_a_checkout_holds_a_home_and_a_project_beside_their_logs(
    work: Path, tmp_path: Path
) -> None:
    assert work == tmp_path
    assert os.environ.get("GIT_CONFIG_GLOBAL") == str(work / "gitconfig")
    assert not read(work / "gitconfig")
    assert os.environ.get("GIT_CONFIG_NOSYSTEM") == "1"
    assert "GIT_CONFIG_COUNT" not in os.environ
    assert os.environ.get("STANDARDS_CACHE") == str(work / "cache")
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
        FrozenList((unit("lint"),)),
        folders=FrozenList(("a", "b")),
        inputs=None,
        chain="chain",
        made=FrozenList((made,)),
    )
    context = given(work)
    assert gate.tools("home", "project") == ()
    assert gate.unready("home", PINS) is None
    assert gate.toolchain(context) == "chain with 2 pins"
    assert gate.generated(context) is None
    assert not FakeGate(FrozenList()).generated(context)
    assert FakeGate(FrozenList()).toolchain(context) == "toolchain with 2 pins"
    assert [found.check for found in gate.units(context)] == ["lint", "made-2"]
    assert context.snapshot is not None
    files = project(context.snapshot)
    assert gate.packages(context) == {
        name: digest(
            FrozenList(
                f"{entry.blob} {entry.path}"
                for entry in files
                if entry.path == f"{name}/lib.py"
            )
        )
        for name in ("a", "b")
    }
    bare = Context("/p", "/h", PINS, None, "/l")
    assert gate.packages(bare) == {"a": digest(()), "b": digest(())}


def test_a_package_of_a_fake_gate_runs_its_language_on_it() -> None:
    gate = FakeGate(FrozenList(), "rust")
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


def test_a_run_starts_on_the_checkout_at_the_commit_tier(work: Path) -> None:
    gate = FakeGate(FrozenList())
    begun = started(work, gate)
    assert begun.package == packaged(gate)
    assert begun.selection == Selection("commit")
    assert (begun.project, begun.home) == (
        str(work / "project"),
        str(work / "home"),
    )
    assert (begun.pins, begun.logs) == (PINS, str(work / "logs"))
    chosen = Selection("step", "verify")
    assert started(work, gate, chosen).selection == chosen


def test_the_fake_runner_logs_the_command_and_its_first_path(
    work: Path,
) -> None:
    log = work / "logs/lint.log"
    command = Command(
        FrozenList(("pass", "--quiet")),
        FrozenOrderedDict({
            "PATH": f"/first{os.pathsep}/second",
            "EXTRA": "more",
        }),
        str(work / "project"),
    )
    assert fake_runner(command, str(log)) == 0
    assert read(log) == "pass --quiet\n/first\nmore\n"
    assert fake_runner(FAIL, str(log)) == 1
    assert read(log) == "fail\n\n\n"
    edit = Command(FrozenList(("edit", "app.py")), cwd=str(work / "project"))
    assert fake_runner(edit, str(log)) == 0
    assert read(work / "project/app.py") == "VALUE = 1\n# edited\n"
    assert calls(work) == ("pass", "fail", "edit")
    assert calls(work) == ()


def test_an_absent_program_is_the_only_one_not_installed() -> None:
    assert not installed(ABSENT, None)
    assert installed("pass", None)


def test_a_host_runs_the_fake_runner_on_a_ticking_clock(work: Path) -> None:
    ran = host(work, 7, LANG="sv")
    assert ran.environment == {"PATH": "/usr/bin", "LANG": "sv"}
    assert ran.interpreter == "/pinned/bin"
    assert (ran.clock(), ran.clock()) == (0.0, 1.0)
    assert ran.present is installed
    assert ran.execute is fake_runner
    assert ran.ceiling == 7
    assert host(work).ceiling == 3600
    _ = ran.write("out\n")
    _ = ran.tell("err\n")
    assert gone(work / "stdout") == "out\n"
    assert gone(work / "stderr") == "err\n"
    assert not gone(work / "stdout")


def test_appending_keeps_what_the_file_held(tmp_path: Path) -> None:
    write(tmp_path / "a/b.txt", "one\n")
    appended(tmp_path / "a/b.txt", "two\n")
    assert read(tmp_path / "a/b.txt") == "one\ntwo\n"
    assert read(str(tmp_path / "a/b.txt")) == "one\ntwo\n"


def test_a_gated_run_tells_each_unit_and_records_the_passes(work: Path) -> None:
    found = gated(work, (unit("lint"), unit("bad", FAIL)))
    assert found.statuses() == (("lint", ".", "passed"), ("bad", ".", "failed"))
    (lint,) = found.of("lint")
    assert lint.log == str(work / "logs/lint.log")
    assert found.of("other") == ()
    assert (found.status, found.run.status) == (1, "failed")
    assert not found.stderr
    assert recorded(work) == {lint.key: "python lint ."}
    assert calls(work) == ("pass", "fail")
    assert not (work / "stdout").exists()


def test_a_gated_run_takes_a_gate_a_selection_and_the_environment(
    work: Path,
) -> None:
    gate = FakeGate(FrozenList((unit("lint"),)), "rust")
    found = gated(work, gate, Selection("commit"), 3600, EXTRA="given")
    assert found.statuses() == (("lint", ".", "passed"),)
    assert read(work / "logs/lint.log") == "pass\n/usr/bin\ngiven\n"
    (lint,) = found.units
    assert recorded(work) == {lint.key: "rust lint ."}
    again = gated(work, gate, Selection("commit", "verify"))
    assert again.statuses() == (("lint", ".", "recorded"),)


def test_a_gated_run_budgets_an_hour_by_default(work: Path) -> None:
    found = gated(work, (unit("lint"),), Selection("step"))
    assert found.stderr.startswith(
        "plan: lint run; no recorded duration; budget 1h 00m\n"
    )


def test_units_run_their_check_at_commit() -> None:
    assert unit("lint") == Unit("lint", "commit", "project", PASS)
    assert unit("bad", FAIL).run == FAIL

    def step(_: Context, _selected: FrozenList[str]) -> Verdict:
        return Verdict("passed")

    assert batch("test", step, "a", "b") == Unit(
        "test", "commit", "packages", step, packages=FrozenList(("a", "b"))
    )
