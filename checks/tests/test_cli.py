import io
import json
import runpy
import sys
from dataclasses import dataclass
lazy from collections.abc import Mapping, Sequence
lazy from pathlib import Path

import pytest
from ordered.types import FrozenList

from checks.cli import main, read
from tests.helpers import decode_json
lazy from checks.base.schema import JsonValue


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


def test_read_skips_missing_paths_and_directories(project: Path) -> None:
    _ = (project / "a.txt").write_text("a\n", encoding="utf-8")
    (project / "folder").mkdir()
    found = read(FrozenList(("a.txt", "absent.txt", "folder")))
    assert found == {"a.txt": "a\n"}


def test_read_normalizes_windows_line_endings(project: Path) -> None:
    _ = (project / "a.txt").write_bytes(b"one\r\ntwo\n")
    assert read(FrozenList(("a.txt",))) == {"a.txt": "one\ntwo\n"}


@dataclass(frozen=True, slots=True)
class Sent:
    source_overrides: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class Extending:
    extends: Sequence[str]


def test_checks_tsgolint_runs_tsgolint_over_the_merged_compiler_config(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
) -> None:
    received = project / "received.json"
    binary = project / "tsgolint"
    _ = binary.write_text(
        f'#!/bin/sh\ncat >"{received}"\necho "$*" >"{project}/arguments"\n'
    )
    binary.chmod(0o755)
    root = project.as_posix()
    merged = project / "merged.json"
    _ = merged.write_text(
        json.dumps({
            "extends": [
                f"{root}/tsconfig.json",
                "/standard/tsconfig.base.json",
            ],
            "compilerOptions": {"typeRoots": [f"{root}/node_modules/@types"]},
        })
    )
    _ = (project / "tsconfig.json").write_text('{"include": ["src"]}\n')
    monkeypatch.setenv("STANDARDS_TSGOLINT", str(binary))
    monkeypatch.setenv("STANDARDS_MERGED_TSCONFIG", str(merged))
    source = f"{root}/src/a.ts"
    included = project / "included.txt"
    _ = included.write_text(f"{source}\n")
    resolved = project / "resolved.json"
    _ = resolved.write_text('{"files": []}')
    monkeypatch.setenv("STANDARDS_COMPILER_FILES", str(included))
    monkeypatch.setenv("STANDARDS_COMPILER_RESOLVED", str(resolved))
    payload: JsonValue = {
        "version": 2,
        "configs": [{"file_paths": [source], "rules": []}],
        "source_overrides": None,
        "report_syntactic": True,
        "report_semantic": True,
    }
    monkeypatch.setattr(
        sys, "argv", [f"{root}/bin/checks-tsgolint", "headless"]
    )
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    assert main() == 0
    assert not capsysbinary.readouterr().out
    assert (project / "arguments").read_text() == "headless\n"
    sent = decode_json(received.read_text(), Sent)
    original = f"{root}/tsconfig.standards-original.json"
    overrides = sent.source_overrides
    assert overrides.get(original) == '{"include": ["src"]}\n'
    redirected = decode_json(
        overrides.get(f"{root}/tsconfig.json", ""), Extending
    )
    assert redirected.extends == [original, "/standard/tsconfig.base.json"]


def test_checks_tsgolint_outside_the_gate_names_what_it_needs(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("STANDARDS_TSGOLINT", raising=False)
    monkeypatch.setattr(
        sys, "argv", [(project / "checks-tsgolint.exe").as_posix(), "headless"]
    )
    assert main() == 2
    assert "STANDARDS_TSGOLINT" in capsys.readouterr().err
