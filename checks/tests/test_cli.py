import runpy
import sys
lazy from collections.abc import Sequence
lazy from pathlib import Path

import pytest

from checks.cli import main


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.mark.parametrize(
    "arguments",
    [(), ("immutability", "a.py"), ("verify-plan", "emit", "0"), ("notes",)],
)
def test_any_other_command_is_refused_with_the_usage(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    arguments: Sequence[str],
) -> None:
    monkeypatch.setattr(sys, "argv", ["checks", *arguments])
    with pytest.raises(SystemExit) as exit_info:
        _ = main()
    assert exit_info.value.code == 2
    captured = capsys.readouterr()
    assert not captured.out
    assert captured.err.startswith("usage: checks")


def test_module_exits_with_the_status(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
) -> None:
    _ = (project / "checks.toml").write_text("[[part]]\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["checks", "verify"])
    with pytest.raises(SystemExit) as exit_info:
        _ = runpy.run_module("checks", run_name="__main__")
    assert exit_info.value.code == 2
    assert capsysbinary.readouterr().err.startswith(b"checks.toml: part 1")
