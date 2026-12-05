import io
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


def invoke(
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
    *arguments: str,
    stdin: str = "",
) -> tuple[int, str]:
    monkeypatch.setattr(sys, "argv", ["checks", *arguments])
    monkeypatch.setattr(sys, "stdin", io.StringIO(stdin))
    status = main()
    return status, capsysbinary.readouterr().out.decode()


PROVEN = '{"status":"proven","missing":[],"checks":[],"suites":[]}'
MISSING = (
    '{"status":"missing","missing":[{"scope":".","unit":"lint","key":"-"}],'
    '"checks":["lint"],"suites":[]}'
)


def test_verify_plan_github_writes_the_outputs_of_a_plan(
    monkeypatch: pytest.MonkeyPatch, capsysbinary: pytest.CaptureFixture[bytes]
) -> None:
    proven = invoke(
        monkeypatch, capsysbinary, "verify-plan", "github", "0", stdin=PROVEN
    )
    assert proven == (0, "missing=false\nchecks=\nsuites=\n")
    missing = invoke(
        monkeypatch, capsysbinary, "verify-plan", "github", "1", stdin=MISSING
    )
    assert missing == (0, "missing=true\nchecks=lint\nsuites=\n")


def test_verify_plan_github_refuses_a_plan_that_disagrees_or_is_no_json(
    monkeypatch: pytest.MonkeyPatch, capsysbinary: pytest.CaptureFixture[bytes]
) -> None:
    status, out = invoke(
        monkeypatch, capsysbinary, "verify-plan", "github", "1", stdin=PROVEN
    )
    disagrees = (
        "verify-plan: Verification plan disagrees with the process exit"
        " status\n"
    )
    assert (status, out) == (1, disagrees)
    status, out = invoke(
        monkeypatch, capsysbinary, "verify-plan", "github", "0", stdin="x"
    )
    assert status == 1
    assert out.startswith("verify-plan: ")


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
    monkeypatch: pytest.MonkeyPatch, capsysbinary: pytest.CaptureFixture[bytes]
) -> None:
    monkeypatch.setattr(sys, "argv", ["checks", "verify-plan", "github", "0"])
    monkeypatch.setattr(sys, "stdin", io.StringIO(MISSING))
    with pytest.raises(SystemExit) as exit_info:
        _ = runpy.run_module("checks", run_name="__main__")
    assert exit_info.value.code == 1
    assert capsysbinary.readouterr().out.startswith(b"verify-plan: ")
