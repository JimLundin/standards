from dataclasses import replace
lazy from pathlib import Path

from checks.cli import checked
from checks.gates.shared import SCC
from checks.plan.parts import Part
from checks.plan.selection import Selection
from checks.runtime.pins import read_pins
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_testkit import gates
from standards_testkit.helpers import STANDARDS, present
from standards_testkit.worktrees import write
lazy import pytest

from standards_python.gates import python


def test_every_declared_tool_names_a_pin_of_tools_env() -> None:
    versions = present(read_pins(STANDARDS)).versions
    declared = python.tools("home", project="home")
    assert all(tool.pin in versions for tool in declared)
    assert all(tool.version and tool.install for tool in declared)


def test_the_gate_names_the_command_that_installs_each_tool() -> None:
    assert python.tools("/s", project="/p") == FrozenList((SCC,))


def test_the_python_gate_reads_no_typescript_lock_pin(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    home = tmp_path / "standards"
    pins = (STANDARDS / "tools.env").read_text(encoding="utf-8")
    write(
        home,
        files=FrozenOrderedDict({
            "tools.env": pins.replace("\nKNIP=", "\nKNIP=0.0.1\n#")
        }),
    )
    (tmp_path / "project").mkdir()
    shell = gates.shell(
        tmp_path / "project",
        environment=FrozenOrderedDict({"UV_PYTHON": "unset"}),
    )
    found = checked(
        Part(language="python", path="."),
        selection=Selection(mode="verify"),
        shell=replace(shell, home=home),
        pins=present(read_pins(home)),
    )
    assert found == 2
    assert "KNIP" not in capsys.readouterr().err
