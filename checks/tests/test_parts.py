import io
import json
import re
import sys
lazy from pathlib import Path

import pytest
from ordered.types import FrozenList

from checks.cli import main
from checks.plan.parts import (
    Part,
    PartDocument,
    Parts,
    gate_command,
    gate_outcome,
    load,
    matrix_entry,
)
from checks.runtime.decoder import decode_toml, optional
from tests.helpers import STANDARDS, assert_lines_name_the_fix, load_suites

LANGUAGES = ("python", "rust", "typescript")
DECLARED = """
[[part]]
language = "python"
path = "checks"
toolchains = ["rust", "node"]

[[part]]
language = "python"
path = "."
checks = ["workflows", "doc-links"]
"""
SUITE = """
[[suite]]
name = "fixtures"
command = ["pytest"]
[[suite.when]]
tier = "step"
"""
README_BLOCK = re.compile(
    r"## This repository\n.*?```bash\n(.*?)```", re.DOTALL
)


def parts(text: str | None) -> Parts:
    loaded = load(optional(decode_toml, text, PartDocument), LANGUAGES)
    assert_lines_name_the_fix(loaded.problems)
    return loaded


def test_load_reads_parts_in_order() -> None:
    assert parts(DECLARED) == Parts(
        FrozenList((
            Part("python", "checks", toolchains=FrozenList(("rust", "node"))),
            Part("python", ".", checks=FrozenList(("workflows", "doc-links"))),
        )),
        FrozenList(),
    )


def test_load_without_a_file_or_parts_declares_none() -> None:
    assert parts(None) == Parts(FrozenList(), FrozenList())
    assert parts(SUITE) == Parts(FrozenList(), FrozenList())


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ('[[part]]\nlanguage = "go"\npath = "a"', "no known language"),
        ('[[part]]\nlanguage = "rust"', "no relative folder"),
        ('[[part]]\nlanguage = "rust"\npath = "/a"', "no relative folder"),
        ('[[part]]\nlanguage = "rust"\npath = "../a"', "no relative folder"),
        ('[[part]]\nlanguage = "rust"\npath = "a/"', "no relative folder"),
        ('[[part]]\nlanguage = "rust"\npath = "a"\nchecks = ["A"]', "checks"),
        (
            '[[part]]\nlanguage = "rust"\npath = "a"\ntoolchains = 1',
            "toolchains",
        ),
        ('[[part]]\nlanguage = "rust"\npath = "a"\nname = "x"', "unknown"),
        (
            (
                '[[part]]\nlanguage = "rust"\npath = "a"\n'
                '[[part]]\nlanguage = "python"\npath = "a"'
            ),
            "repeats the path `a`",
        ),
        ("[[part]", "correct the TOML"),
    ],
)
def test_load_names_each_problem(text: str, problem: str) -> None:
    (found,) = parts(text).problems
    assert problem in found


def test_a_part_with_problems_is_not_declared() -> None:
    loaded = parts(f'{DECLARED}\n[[part]]\nlanguage = "go"\npath = "x"')
    assert [part.path for part in loaded.entries] == ["checks", "."]


def test_suites_accept_the_part_table_beside_them() -> None:
    loaded = load_suites(f"{DECLARED}{SUITE}", "python", None)
    assert not loaded.problems
    assert [suite.name for suite in loaded.entries] == ["fixtures"]


def test_gate_command_runs_only_a_part_s_checks() -> None:
    whole, root = parts(DECLARED).entries
    assert gate_command(whole, "step") == ("python", "step", "checks")
    assert readme_line(root, "commit") == (
        "checks gate python commit --checks=workflows,doc-links ."
    )


def test_gate_outcome_names_the_failed_parts() -> None:
    declared_parts = parts(DECLARED).entries
    assert gate_outcome(declared_parts, (0, 0)).status == 0
    failed = gate_outcome(declared_parts, (0, 1))
    assert (failed.status, failed.lines) == (1, ("checks gate-all: failed: .",))


def test_matrix_entry_is_what_the_workflow_reads() -> None:
    whole, root = parts(DECLARED).entries
    assert matrix_entry(whole) == {
        "language": "python",
        "path": "checks",
        "checks": "",
        "toolchains": ["rust", "node"],
    }
    assert matrix_entry(root) == {
        "language": "python",
        "path": ".",
        "checks": "workflows,doc-links",
        "toolchains": [],
    }


def readme_line(part: Part, tier: str) -> str:
    return " ".join(("checks gate", *gate_command(part, tier)))


def printed(entries: Parts) -> str:
    listed = [matrix_entry(part) for part in entries.entries]
    return json.dumps(listed, separators=(",", ":"))


def declared() -> Parts:
    text = (STANDARDS / "checks.toml").read_text(encoding="utf-8")
    loaded = parts(text)
    assert not loaded.problems
    return loaded


def test_the_readme_runs_each_declared_part() -> None:
    readme = (STANDARDS / "README.md").read_text(encoding="utf-8")
    block = README_BLOCK.search(readme)
    assert block is not None
    assert block.group(1).splitlines() == [
        readme_line(part, "commit") for part in declared().entries
    ]


def test_each_declared_part_is_a_folder() -> None:
    assert all((STANDARDS / part.path).is_dir() for part in declared().entries)


def invoke(
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
    *arguments: str,
) -> tuple[int, str, str]:
    monkeypatch.setattr(sys, "argv", ["checks", *arguments])
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    status = main()
    captured = capsysbinary.readouterr()
    return status, captured.out.decode(), captured.err.decode()


def test_parts_prints_the_declared_parts_as_json(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
) -> None:
    _ = (tmp_path / "checks.toml").write_text(DECLARED, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    status, out, err = invoke(monkeypatch, capsysbinary, "parts")
    assert (status, out, err) == (0, f"{printed(parts(DECLARED))}\n", "")


def test_parts_github_appends_the_parts_to_the_step_outputs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
) -> None:
    _ = (tmp_path / "checks.toml").write_text(DECLARED, encoding="utf-8")
    outputs = tmp_path / "outputs"
    _ = outputs.write_text("before=1\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_OUTPUT", str(outputs))
    assert invoke(monkeypatch, capsysbinary, "parts", "github") == (0, "", "")
    assert outputs.read_text(encoding="utf-8") == (
        f"before=1\nparts={printed(parts(DECLARED))}\n"
    )


def test_parts_and_gate_all_refuse_a_declaration_with_problems(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
) -> None:
    _ = (tmp_path / "checks.toml").write_text(
        '[[part]]\nlanguage = "go"\npath = "x"', encoding="utf-8"
    )
    monkeypatch.chdir(tmp_path)
    for arguments in (("parts",), ("gate-all", "commit")):
        status, out, err = invoke(monkeypatch, capsysbinary, *arguments)
        assert (status, out) == (2, "")
        assert "no known language" in err


def test_gate_all_runs_each_part_and_names_the_failed_ones(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
) -> None:
    _ = (tmp_path / "checks.toml").write_text(DECLARED, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    ran: list[FrozenList[str]] = []

    def streamed(*arguments: str) -> int:
        ran.append(FrozenList(arguments))
        return int("." in arguments)

    monkeypatch.setattr("checks.runtime.process.streamed", streamed)
    status, out, err = invoke(monkeypatch, capsysbinary, "gate-all", "step")
    assert status == 1
    gate = (sys.executable, "-I", "-m", "checks", "gate", "python", "step")
    assert ran == [
        (*gate, "checks"),
        (*gate, "--checks=workflows,doc-links", "."),
    ]
    assert out == "checks gate-all: python checks\nchecks gate-all: python .\n"
    assert err == "checks gate-all: failed: .\n"


FOLDER = (
    "has no relative folder in `path`; fix: set `path` to the folder of the"
    ' part from the root, such as `path = "checks"`, or `"."` for the root'
)
LIST = "of lowercase letters, digits and -, such as"


@pytest.mark.parametrize(
    ("text", "problems"),
    [
        (
            "[[part]]\npath = 'a\\b'\nlanguage = \"rust\"",
            (f"checks.toml: part 1 {FOLDER}",),
        ),
        (
            '[[part]]\nlanguage = "go"\npath = "a"',
            (
                "checks.toml: part 1 has no known language; fix: set"
                " `language` to `python` or `rust` or `typescript`",
            ),
        ),
        (
            '[[part]]\nlanguage = "rust"\npath = "a"\nchecks = ["A"]\n'
            "toolchains = [1]",
            (
                f'checks.toml: part 1 checks must be a list of strings; fix:'
                f" write it as a list of non-empty strings {LIST}"
                ' `checks = ["doc-links"]`',
                f"checks.toml: part 1 toolchains must be a list of strings;"
                f" fix: write it as a list of non-empty strings {LIST}"
                ' `toolchains = ["node"]`',
            ),
        ),
        (
            '[[part]]\nlanguage = "rust"\npath = "a"\nname = "x"',
            (
                "checks.toml: part 1 has unknown keys: name; fix: remove them,"
                " keeping `language`, `path`, `checks`, `toolchains`",
            ),
        ),
        (
            '[[part]]\nlanguage = "rust"\npath = "a"\n'
            '[[part]]\nlanguage = "rust"\npath = "b"\n'
            '[[part]]\nlanguage = "go"\npath = "a"',
            (
                "checks.toml: part 3 has no known language; fix: set"
                " `language` to `python` or `rust` or `typescript`",
                "checks.toml: part 3 repeats the path `a`; fix: declare each"
                " folder once",
            ),
        ),
        (
            '[[part]]\nlanguage = "go"\npath = "a"\n'
            '[[part]]\nlanguage = "rust"\npath = "/b"',
            (
                "checks.toml: part 1 has no known language; fix: set"
                " `language` to `python` or `rust` or `typescript`",
                f"checks.toml: part 2 {FOLDER}",
            ),
        ),
    ],
)
def test_load_words_each_problem_in_full(
    text: str, problems: tuple[str, ...]
) -> None:
    assert parts(text).problems == problems


def test_load_declares_no_parts_from_malformed_toml() -> None:
    assert parts("[[part]").entries == FrozenList()


def test_gate_outcome_lists_every_failed_part() -> None:
    declared_parts = parts(DECLARED).entries
    failed = gate_outcome(declared_parts, (1, 1))
    assert failed.lines == ("checks gate-all: failed: checks, .",)


def test_gate_outcome_needs_a_status_for_each_part() -> None:
    with pytest.raises(ValueError, match="zip"):
        _ = gate_outcome(parts(DECLARED).entries, (0,))
