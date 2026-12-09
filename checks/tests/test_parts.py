import io
import sys
lazy from collections.abc import Iterator, Sequence
lazy from pathlib import Path

import pytest
from ordered.types import FrozenList
from standards_testkit.fixes import assert_lines_name_the_fix
from standards_testkit.helpers import STANDARDS, load_suites

from checks.cli import main
from checks.plan.parts import Part, PartDocument, Parts, load, staged
from checks.runtime.decoder import decode_toml, optional
from checks.runtime.process import run as spawned
from tests.test_gate import register
lazy from checks.runtime.process import ProcessResult

LANGUAGES = ("python", "rust", "typescript")
DECLARED = """
[[part]]
language = "python"
path = "checks"

[[part]]
language = "python"
path = "."
checks = ["workflows", "doc-links"]
"""
SUITE = """
[[check]]
name = "fixtures"
command = ["pytest"]
"""


def parts(text: str | None) -> Parts:
    loaded = load(optional(decode_toml, text, PartDocument), LANGUAGES)
    assert_lines_name_the_fix(loaded.problems)
    return loaded


def test_load_reads_parts_in_order() -> None:
    assert parts(DECLARED) == Parts(
        FrozenList((
            Part("python", "checks"),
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


def declared() -> Parts:
    text = (STANDARDS / "checks.toml").read_text(encoding="utf-8")
    loaded = parts(text)
    assert not loaded.problems
    return loaded


def test_each_declared_part_is_a_folder() -> None:
    assert all((STANDARDS / part.path).is_dir() for part in declared().entries)


def invoke(
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
    *arguments: str,
) -> tuple[int, str, str]:
    monkeypatch.setattr(sys, "argv", ["checks", *arguments])
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    register(monkeypatch)
    status = main()
    captured = capsysbinary.readouterr()
    return status, captured.out.decode(), captured.err.decode()


def test_run_and_verify_refuse_a_declaration_with_problems(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
) -> None:
    _ = (tmp_path / "checks.toml").write_text(
        '[[part]]\nlanguage = "go"\npath = "x"', encoding="utf-8"
    )
    monkeypatch.chdir(tmp_path)
    for arguments in (("run",), ("verify",)):
        status, out, err = invoke(monkeypatch, capsysbinary, *arguments)
        assert (status, out) == (2, "")
        assert "no known language" in err


MISSING = (
    '{"status":"missing","missing":[{"scope":"checks","unit":"mutation",'
    '"key":"-"}],"checks":["mutation"],"suites":[]}'
)


def printing(plan: str, status: int) -> ProcessResult:
    script = f"import sys; print({plan!r}); sys.exit({status})"
    return spawned(sys.executable, "-c", script)


FOLDER = (
    "has no relative folder in `path`; fix: set `path` to the folder of the"
    ' part from the root, such as `path = "checks"`, or `"."` for the root'
)
LANGUAGE = "has no known language; fix: set `language` to `python` or `rust` or `typescript`"
LIST = (
    "must be a list of strings; fix: write it as a list of non-empty strings"
    " of lowercase letters, digits and -, such as"
)
BAD_LISTS = '[[part]]\nlanguage = "rust"\npath = "a"\nchecks = ["A"]\n'
REPEATED = (
    '[[part]]\nlanguage = "rust"\npath = "a"\n'
    '[[part]]\nlanguage = "rust"\npath = "b"\n'
    '[[part]]\nlanguage = "go"\npath = "a"'
)
TWO_BAD = '[[part]]\nlanguage = "go"\npath = "a"\n[[part]]\nlanguage = "rust"\npath = "/b"'
REPEATS = (
    "checks.toml: part 3 repeats the path `a`; fix: declare each folder once"
)
UNKNOWN = (
    "checks.toml: part 1 has unknown keys: name; fix: remove them, keeping"
    " `language`, `path`, `checks`"
)


@pytest.mark.parametrize(
    ("text", "problems"),
    [
        (
            "[[part]]\npath = 'a\\b'\nlanguage = \"rust\"",
            [f"checks.toml: part 1 {FOLDER}"],
        ),
        (
            '[[part]]\nlanguage = "go"\npath = "a"',
            [f"checks.toml: part 1 {LANGUAGE}"],
        ),
        (
            BAD_LISTS,
            [f'checks.toml: part 1 checks {LIST} `checks = ["doc-links"]`'],
        ),
        ('[[part]]\nlanguage = "rust"\npath = "a"\nname = "x"', [UNKNOWN]),
        (REPEATED, [f"checks.toml: part 3 {LANGUAGE}", REPEATS]),
        (
            TWO_BAD,
            [
                f"checks.toml: part 1 {LANGUAGE}",
                f"checks.toml: part 2 {FOLDER}",
            ],
        ),
    ],
)
def test_load_words_each_problem_in_full(
    text: str, problems: Sequence[str]
) -> None:
    assert list(parts(text).problems) == problems


def test_load_declares_no_parts_from_malformed_toml() -> None:
    assert parts("[[part]").entries == FrozenList()


def test_run_names_a_part_that_is_not_declared(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
) -> None:
    _ = (tmp_path / "checks.toml").write_text(DECLARED, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    status, out, err = invoke(monkeypatch, capsysbinary, "run", "gone")
    assert (status, out) == (2, "")
    assert err == (
        "checks run: gone is no part of checks.toml; fix: name one of"
        " checks, .\n"
    )


def unreached() -> Iterator[FrozenList[int]]:
    yield FrozenList((0, 1))
    raise AssertionError


def test_the_stages_stop_after_the_first_that_fails() -> None:
    assert staged(unreached()) == (0, 1)
    assert staged((FrozenList((0, 0)), FrozenList((0, 2)))) == (0, 2)
    assert staged(()) == ()
