import io
import json
import runpy
import sys
from dataclasses import dataclass
lazy from collections.abc import Mapping, Sequence
lazy from pathlib import Path

import pytest
from ordered import FrozenList, FrozenOrderedDict

from checks.base.decoding import JsonValue, decode_json
from checks.base.values import Inputs, Request
from checks.cli import gather, main, read
from checks.commands import TOOLS, request, run
from checks.runtime import git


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


def test_tools_dispatch_to_each_tool() -> None:
    assert tuple(TOOLS) == (
        "clippy-config",
        "compiler-config",
        "core-libraries",
        "doc-links",
        "glossary",
        "immutability",
        "knip-config",
        "knip-stale",
        "mode",
        "oxlint-validate",
        "passed",
        "policy",
        "purity",
        "rust-api",
        "rust-core",
        "rust-flaky",
        "rust-mutation",
        "rust-roots",
        "rust-shell",
        "rust-shell-share",
        "sides",
        "slop",
        "structure",
        "typescript-api",
        "typescript-entry",
        "typescript-layers",
        "typescript-audit-globs",
        "typescript-lint-stale",
        "typescript-knip-stale",
        "typescript-mutation-stale",
        "typescript-shell",
        "typescript-shell-share",
        "units",
        "verify-plan",
        "workflows",
        "ruff-config",
        "ruff-stale",
        "basedpyright-config",
        "installed-version",
        "globs",
        "oxlint-config",
        "filter-mutmut",
        "filter-vulture",
        "stryker-mutate",
        "stryker-config",
        "nextest-config",
    )
    assert request(("immutability", "a.py"), Inputs()) == Request(
        FrozenList(("exceptions.toml", "a.py"))
    )
    texts = FrozenOrderedDict({"a.py": "x = 1\n"})
    assert tuple(run(("immutability", "a.py"), Inputs(texts)).lines) == (
        "All checks passed",
    )


def test_slop_reads_stdin_and_accepts_an_empty_stream(
    monkeypatch: pytest.MonkeyPatch, capsysbinary: pytest.CaptureFixture[bytes]
) -> None:
    assert request(("slop",), Inputs()).stdin
    assert invoke(monkeypatch, capsysbinary, "slop") == (
        0,
        "All checks passed\n",
    )


def test_read_skips_missing_paths_and_directories(project: Path) -> None:
    _ = (project / "a.txt").write_text("é\n", encoding="utf-8")
    (project / "folder").mkdir()
    assert read(FrozenList(("a.txt", "missing.txt", "folder"))) == {
        "a.txt": "é\n"
    }


def test_gather_reads_in_rounds_and_only_once(project: Path) -> None:
    _ = (project / "m.json").write_text(
        json.dumps({
            "target_directory": project.as_posix(),
            "packages": [
                {"name": "c", "targets": [{"name": "c", "kind": ["lib"]}]}
            ],
        }),
        encoding="utf-8",
    )
    (project / "doc").mkdir()
    _ = (project / "doc" / "c.json").write_text("{}", encoding="utf-8")
    inputs = gather(FrozenList(("rust-api", "m.json", "c")))
    assert tuple(inputs.texts) == ("m.json", f"{project.as_posix()}/doc/c.json")
    assert not inputs.stdin
    assert inputs.cwd == str(project)


def test_main_prints_lines_and_returns_the_status(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
) -> None:
    _ = (project / "a.py").write_text("x = {1}\n", encoding="utf-8")
    status, out = invoke(monkeypatch, capsysbinary, "immutability", "a.py")
    assert status == 1
    assert out == (
        "a.py:1:5: IMM004 a set literal iterates in hash order, which changes "
        "per process; fix: use FrozenOrderedSet\nFound 1 issues\n"
    )


def test_main_runs_the_notes_in_the_working_directory(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
) -> None:
    key = "1" * 40
    assert git.git(str(project), "init", "-q").returncode == 0
    status, out = invoke(
        monkeypatch, capsysbinary, "notes", "record", key, "python lint ."
    )
    assert (status, out) == (0, f"{key}\n")
    status, out = invoke(monkeypatch, capsysbinary, "notes", "lookup")
    assert (status, out) == (0, f"{key}\n")
    assert (
        git.git(str(project), "remote", "add", "origin", "gone").returncode == 0
    )
    monkeypatch.setattr(
        sys, "argv", ["checks", "notes", "fetch", "--if-present"]
    )
    assert main() == 1
    out, err = capsysbinary.readouterr()
    assert not out
    assert err.startswith(b"git fetch failed: fatal: 'gone' does not appear")


def test_main_reads_stdin_only_when_asked(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
) -> None:
    _ = (project / "exceptions.toml").write_text(
        '[[exception]]\npath = "app/x.py"\nrule = "mutation"\nreason = "r"\n',
        encoding="utf-8",
    )
    lines = "app.x.f__mutmut_1: survived\napp.y.g__mutmut_2: survived\n"
    status, out = invoke(
        monkeypatch, capsysbinary, "filter-mutmut", stdin=lines
    )
    assert (status, out) == (0, "app.y.g__mutmut_2: survived\n")
    status, out = invoke(
        monkeypatch, capsysbinary, "globs", "mutation", stdin=lines
    )
    assert (status, out) == (0, '["app/x.py"]\n')


def test_main_writes_what_the_core_returns(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
) -> None:
    root = project.as_posix()
    _ = (project / "m.json").write_text(
        json.dumps({
            "workspace_root": root,
            "packages": [
                {
                    "name": "demo",
                    "targets": [
                        {"kind": ["bin"], "src_path": f"{root}/src/main.rs"}
                    ],
                }
            ],
        }),
        encoding="utf-8",
    )
    record = {
        "root": f"{root}/src/main.rs",
        "path": f"{root}/src/main.rs",
        "function": "main",
        "line": 1,
        "decisions": 1,
    }
    _ = (project / "d.jsonl").write_text(json.dumps(record), encoding="utf-8")
    status, out = invoke(
        monkeypatch,
        capsysbinary,
        "rust-shell",
        "m.json",
        "d.jsonl",
        "files.json",
    )
    assert (status, out) == (0, "shell makes 1 of 1 decisions\n")
    assert (project / "files.json").read_text(
        encoding="utf-8"
    ) == '["src/main.rs"]'


def test_shell_projection_refuses_a_malformed_units_record(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
) -> None:
    _ = (project / "units.json").write_text(
        '[["package", "app"], ["unit", "lint", "."]]', encoding="utf-8"
    )
    assert invoke(
        monkeypatch, capsysbinary, "shell-project", "units", "units.json", "."
    ) == (1, "")
    assert tuple(project.iterdir()) == (project / "units.json",)


def test_shell_projects_units_without_joining_fields(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
) -> None:
    scope = "src/a b\t[quoted]\n"
    command = "printf\t%s\\n\ta b"
    _ = (project / "units.json").write_text(
        json.dumps([
            ("unit", "lint", scope, "abc"),
            ("package", scope),
            ("format-file", f"{scope}/main.ts", scope),
            ("unit", "suite", "demo", "xyz"),
            ("suite", "demo", command),
            ("problem", "first line\nsecond line"),
        ]),
        encoding="utf-8",
    )
    assert invoke(
        monkeypatch, capsysbinary, "shell-project", "units", "units.json", "."
    ) == (0, "")
    assert (project / "checks").read_bytes() == b"lint\0suite\0"
    assert (project / "scopes").read_bytes() == f"{scope}\0demo\0".encode()
    assert (project / "keys").read_bytes() == b"abc\0xyz\0"
    assert (project / "packages").read_bytes() == f"{scope}\0".encode()
    assert (
        project / "format-files"
    ).read_bytes() == f"{scope}/main.ts\0".encode()
    assert (project / "format-scopes").read_bytes() == f"{scope}\0".encode()
    assert (project / "suite-names").read_bytes() == b"demo\0"
    assert (project / "suite-commands").read_bytes() == f"{command}\0".encode()
    assert (project / "problems").read_bytes() == b"first line\nsecond line\0"


def test_shell_projects_sides_in_listing_order(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
) -> None:
    source = "src/name with space\t.py"
    test = "tests/test_'quoted'\n.py"
    _ = (project / "sides.json").write_text(
        json.dumps([("tests", test), ("sources", source)]), encoding="utf-8"
    )
    assert invoke(
        monkeypatch, capsysbinary, "shell-project", "sides", "sides.json", "."
    ) == (0, "")
    assert (project / "files").read_bytes() == f"{test}\0{source}\0".encode()
    assert (project / "sources").read_bytes() == f"{source}\0".encode()
    assert (project / "tests").read_bytes() == f"{test}\0".encode()


def test_main_writes_utf8(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
) -> None:
    _ = (project / "é.py").write_text("x = {1}\n", encoding="utf-8")
    _, out = invoke(monkeypatch, capsysbinary, "immutability", "é.py")
    assert out.startswith("é.py:1:5: IMM004")


def test_module_exits_with_the_status(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
) -> None:
    _ = (project / "a.py").write_text("x = {1}\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["checks", "immutability", "a.py"])
    with pytest.raises(SystemExit) as exit_info:
        _ = runpy.run_module("checks", run_name="__main__")
    assert exit_info.value.code == 1
    assert capsysbinary.readouterr().out.endswith(b"Found 1 issues\n")


def test_read_normalizes_windows_line_endings(project: Path) -> None:
    _ = (project / "a.txt").write_bytes(b"one\r\ntwo\n")
    assert read(FrozenList(("a.txt",))) == {"a.txt": "one\ntwo\n"}


def test_main_resolves_paths_against_the_working_directory(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
) -> None:
    (project / "conf").mkdir()
    _ = (project / "conf" / "stryker.json").write_text(
        '{"mutate": ["src/**"]}', encoding="utf-8"
    )
    _ = (project / "exceptions.toml").write_text(
        '[[exception]]\npath = "src/a.ts"\nrule = "mutation"\nreason = "r"\n',
        encoding="utf-8",
    )
    _ = (project / "conf" / "layers.json").write_text(
        '[{"layer": "core", "folder": ".", "path": "src/a.ts"}]',
        encoding="utf-8",
    )
    status, out = invoke(
        monkeypatch,
        capsysbinary,
        "stryker-mutate",
        "conf/stryker.json",
        "conf/layers.json",
    )
    assert (status, out) == (0, "src/**,!src/a.ts\n")


def test_main_reports_invalid_workflow_data_without_input(
    monkeypatch: pytest.MonkeyPatch, capsysbinary: pytest.CaptureFixture[bytes]
) -> None:
    record = '{"line": "unpublished value"}'
    status, out = invoke(monkeypatch, capsysbinary, "workflows", stdin=record)
    assert status == 1
    assert out.startswith("workflows: Invalid JSON for ActionlintError")
    assert "unpublished value" not in out
    assert not capsysbinary.readouterr().err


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
    monkeypatch.delenv("STANDARDS_COMPILER_FILES", raising=False)
    monkeypatch.delenv("STANDARDS_COMPILER_RESOLVED", raising=False)
    payload: JsonValue = {
        "version": 2,
        "configs": [],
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
