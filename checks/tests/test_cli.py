from sys import executable
lazy from collections.abc import Sequence
lazy from pathlib import Path

import pytest
from standards_runtime.collections import FrozenList
from standards_testkit.gates import shell

from checks.cli import commanded
from checks.runtime.process import run


@pytest.mark.parametrize(
    "arguments",
    FrozenList((
        (),
        ("immutability", "a.py"),
        ("verify-plan", "emit", "0"),
        ("notes",),
    )),
)
def test_any_other_command_is_refused_with_the_usage(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], arguments: Sequence[str]
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        _ = commanded(shell(tmp_path), given=arguments)
    assert exit_info.value.code == 2
    captured = capsys.readouterr()
    assert not captured.out
    assert captured.err.startswith("usage: checks")


def test_module_exits_with_the_status(tmp_path: Path) -> None:
    _ = (tmp_path / "checks.toml").write_text("[[part]]\n", encoding="utf-8")
    done = run(executable, "-m", "checks", "verify", cwd=str(tmp_path))
    assert done.returncode == 2
    assert done.stderr.startswith("checks.toml: part 1")
