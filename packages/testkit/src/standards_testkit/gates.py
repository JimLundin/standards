import sys
from pathlib import Path
from typing import Final
lazy from collections.abc import Mapping

from checks.plan.declaration import Context
from checks.plan.units import pins_of
from checks.runtime import pins as runtime_pins
from checks.runtime.git import worktree
from checks.runtime.pins import read_pins
from checks.runtime.process import run
from ordered.types import FrozenList
lazy import pytest
lazy from checks.runtime.process import ProcessResult

from standards_testkit.contexts import logs_of
from standards_testkit.helpers import STANDARDS
from standards_testkit.worktrees import held, repository, write

PINS: Final = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
CALLS: Final = "calls"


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
    kept = logs_of(project, logs, beside=(project.parent / "logs").is_dir())
    return Context(
        str(project), str(STANDARDS), PINS, worktree(str(project)), str(kept)
    )


def log(given: Context, check: str) -> str:
    return Path(given.logs, f"{check}.log").read_text(encoding="utf-8")


def recorded(project: Path, name: str) -> FrozenList[str]:
    return FrozenList(held(project.parent / name).splitlines())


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
