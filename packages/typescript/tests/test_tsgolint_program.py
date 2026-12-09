import io
import json
import sys
from dataclasses import dataclass
from typing import final
lazy from collections.abc import Mapping, Sequence
lazy from pathlib import Path

import pytest
from ordered.types import FrozenList
from standards_testkit.helpers import decode_json
lazy from checks.base.schema import JsonValue

from standards_typescript.gates.tsgolint import main, read


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_read_skips_missing_paths_and_directories(project: Path) -> None:
    _ = (project / "a.txt").write_text("a\n", encoding="utf-8")
    (project / "folder").mkdir()
    found = read(FrozenList(("a.txt", "absent.txt", "folder")))
    assert found == {"a.txt": "a\n"}


def test_read_normalizes_windows_line_endings(project: Path) -> None:
    _ = (project / "a.txt").write_bytes(b"one\r\ntwo\n")
    assert read(FrozenList(("a.txt",))) == {"a.txt": "one\ntwo\n"}


@final
@dataclass(frozen=True, slots=True)
class Sent:
    source_overrides: Mapping[str, str]


@final
@dataclass(frozen=True, slots=True)
class Extending:
    extends: Sequence[str]


def fake_tsgolint(project: Path) -> Path:
    binary = project / "tsgolint"
    received = project / "received.json"
    _ = binary.write_text(
        f'#!/bin/sh\ncat >"{received}"\necho "$*" >"{project}/arguments"\n'
    )
    binary.chmod(0o755)
    return binary


def launcher_of(project: Path, source: str) -> Path:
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
    included = project / "included.txt"
    _ = included.write_text(f"{source}\n")
    resolved = project / "resolved.json"
    _ = resolved.write_text('{"files": []}')
    _ = (project / "launcher.json").write_text(
        json.dumps({
            "binary": str(fake_tsgolint(project)),
            "merged": str(merged),
            "included": str(included),
            "resolved": str(resolved),
        })
    )
    return project / "launcher"


def test_checks_tsgolint_runs_tsgolint_over_the_merged_compiler_config(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
) -> None:
    root = project.as_posix()
    source = f"{root}/src/a.ts"
    launcher = launcher_of(project, source)
    payload: JsonValue = {
        "version": 2,
        "configs": [{"file_paths": [source], "rules": []}],
        "source_overrides": None,
        "report_syntactic": True,
        "report_semantic": True,
    }
    monkeypatch.setattr(
        sys, "argv", [f"{root}/bin/checks-tsgolint", str(launcher), "headless"]
    )
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    assert main() == 0
    assert not capsysbinary.readouterr().out
    assert (project / "arguments").read_text() == "headless\n"
    sent = decode_json((project / "received.json").read_text(), Sent)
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
    monkeypatch.setattr(
        sys, "argv", [(project / "checks-tsgolint.exe").as_posix(), "headless"]
    )
    assert main() == 2
    assert "the file of its settings" in capsys.readouterr().err
