import sys
lazy from pathlib import Path

from checks.cli import checked
from checks.gates.shared import SCC
from checks.plan.parts import Part
from checks.plan.selection import Selection
from checks.runtime import pins as runtime_pins
from checks.runtime.pins import read_pins
from checks.runtime.process import run
from ordered.types import FrozenList
from standards_testkit.helpers import STANDARDS
from standards_testkit.worktrees import write
lazy import pytest
lazy from checks.runtime.process import ProcessResult

from standards_python.gates import python


def test_every_declared_tool_names_a_pin_of_tools_env() -> None:
    versions = read_pins(STANDARDS).versions
    declared = python.tools("home", "home")
    assert all(tool.pin in versions for tool in declared)
    assert all(tool.version and tool.install for tool in declared)


def test_the_gate_names_the_command_that_installs_each_tool() -> None:
    assert python.tools("/s", "/p") == FrozenList((SCC,))


def test_the_python_gate_reads_no_typescript_lock_pin(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    home = tmp_path / "standards"
    pins = (STANDARDS / "tools.env").read_text(encoding="utf-8")
    write(home, {"tools.env": pins.replace("\nKNIP=", "\nKNIP=0.0.1\n#")})
    (tmp_path / "project").mkdir()
    monkeypatch.chdir(tmp_path / "project")
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setenv("UV_PYTHON", "unset")
    versions = " ".join(read_pins(STANDARDS).versions.values())

    def probe(*_: str) -> ProcessResult:
        return run(
            sys.executable, "-c", f"import sys; sys.stderr.write({versions!r})"
        )

    monkeypatch.setattr(runtime_pins, "run", probe)
    monkeypatch.setattr("checks.cli.standards", lambda: home)
    assert (
        checked(Part("python", "."), Selection("verify"), home, read_pins(home))
        == 2
    )
    assert "KNIP" not in capsys.readouterr().err
