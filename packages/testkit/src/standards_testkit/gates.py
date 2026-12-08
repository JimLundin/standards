import sys
from pathlib import Path
lazy from collections.abc import Mapping, Sequence

from checks.base.values import Verdict
from checks.plan.declaration import Command, Context
from checks.plan.units import pins_of
from checks.runtime import pins as runtime_pins
from checks.runtime.git import worktree
from checks.runtime.pins import read_pins
from checks.runtime.process import run
from ordered.types import FrozenList
lazy import pytest
lazy from checks.plan.declaration import Unit
lazy from checks.runtime.process import ProcessResult

from standards_testkit.helpers import STANDARDS
from standards_testkit.worktrees import repository, write

PINS = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
CALLS = "calls"


def entered(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    work = repository(tmp_path, monkeypatch)
    monkeypatch.chdir(work)
    return work


def stubbed(
    root: Path, monkeypatch: pytest.MonkeyPatch, stubs: Mapping[str, str]
) -> Path:
    folder = root.parent / "bin"
    write(folder, stubs)
    for name in stubs:
        (folder / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}:/usr/bin:/bin")
    return folder


def context(project: Path, logs: Path | None = None) -> Context:
    beside = project.parent / "logs"
    kept = logs or (
        beside if beside.is_dir() else project.parent.parent / "logs"
    )
    return Context(
        str(project), str(STANDARDS), PINS, worktree(str(project)), str(kept)
    )


def ran(unit: Unit, given: Context, selected: Sequence[str] = ()) -> Verdict:
    match unit.run:
        case Command():
            raise AssertionError(unit.check)
        case Verdict() as verdict:
            return verdict
        case step:
            return step(given, FrozenList(selected))


def log(given: Context, check: str) -> str:
    return Path(given.logs, f"{check}.log").read_text(encoding="utf-8")


def recorded(project: Path, name: str) -> FrozenList[str]:
    found = project.parent / name
    if not found.is_file():
        return FrozenList()
    return FrozenList(found.read_text(encoding="utf-8").splitlines())


def calls(project: Path) -> FrozenList[str]:
    return recorded(project, CALLS)


def printing(text: str, status: int = 0) -> FrozenList[str]:
    script = f"import sys; sys.stderr.write({text!r}); sys.exit({status})"
    return FrozenList((sys.executable, "-c", script))


def at_pins(monkeypatch: pytest.MonkeyPatch) -> None:
    versions = " ".join(read_pins(STANDARDS).versions.values())

    def probe(*_: str) -> ProcessResult:
        return run(*printing(versions))

    monkeypatch.setattr(runtime_pins, "run", probe)
