import io
import json
import re
import sys
lazy from collections.abc import Sequence
lazy from pathlib import Path

import pytest
from ordered.types import FrozenList
from standards_testkit.fixes import assert_lines_name_the_fix
from standards_testkit.helpers import STANDARDS, load_suites

from checks.cli import main
from checks.plan.parts import (
    REPROVE,
    UNPROVEN,
    Part,
    PartDocument,
    Parts,
    gate_command,
    gate_outcome,
    load,
    matrix,
    proof,
    unverified,
    verifying,
)
from checks.runtime.decoder import decode_toml, optional
from checks.runtime.process import run as spawned
from tests.test_gate import register
lazy from checks.runtime.process import ProcessResult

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


def test_matrix_groups_the_parts_by_their_toolchains() -> None:
    extra = (
        '[[part]]\nlanguage = "rust"\npath = "r"\ntoolchains = ["node", "rust"]'
    )
    assert matrix(parts(f"{DECLARED}{extra}").entries) == [
        {"toolchains": "node,rust", "paths": ["checks", "r"]},
        {"toolchains": "", "paths": ["."]},
    ]


def test_the_queue_proves_step_and_mutation_and_verifies_them() -> None:
    whole, root = parts(DECLARED).entries
    mutation = ("python", "release", "--checks=mutation", "--suites=")
    assert proof(whole, "queue") == (
        ("python", "step", "checks"),
        (*mutation, "checks"),
        ("python", "step", "--verify", "checks"),
        (*mutation, "--verify", "checks"),
    )
    only = ("python", "step", "--checks=workflows,doc-links")
    assert proof(root, "queue") == ((*only, "."), (*only, "--verify", "."))


def test_main_runs_the_rest_of_release_and_verifies_it() -> None:
    whole, _ = parts(DECLARED).entries
    assert proof(whole, "main") == (
        ("python", "release", "checks"),
        ("python", "release", "--verify", "checks"),
    )


def test_the_queue_verifies_the_plans_of_step_and_mutation() -> None:
    whole, root = parts(DECLARED).entries
    assert verifying(whole, "queue") == (
        ("python", "step", "--verify-plan", "checks"),
        (
            "python",
            "release",
            "--checks=mutation",
            "--suites=",
            "--verify-plan",
            "checks",
        ),
    )
    only = ("python", "step", "--checks=workflows,doc-links")
    assert verifying(root, "queue") == ((*only, "--verify-plan", "."),)


def test_an_unverified_unit_is_named_with_the_local_proof_to_run() -> None:
    assert unverified(()).status == 0
    found = unverified(("checks: mutation in checks",))
    assert found.status == 1
    assert found.lines == (
        "checks gate-all: no recorded pass for checks: mutation in checks",
        REPROVE,
    )
    assert_lines_name_the_fix(found.lines[-1:])


def readme_line(part: Part, tier: str) -> str:
    return " ".join(("checks gate", *gate_command(part, tier)))


def printed(entries: Parts) -> str:
    return json.dumps(matrix(entries.entries), separators=(",", ":"))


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
    register(monkeypatch)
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
    assert out == (
        "checks gate-all: gate python step checks\n"
        "checks gate-all: gate python step --checks=workflows,doc-links .\n"
    )
    assert err == "checks gate-all: failed: .\n"


def test_gate_all_stops_a_part_at_its_first_failure_and_names_unproven(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
) -> None:
    _ = (tmp_path / "checks.toml").write_text(DECLARED, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    ran: list[FrozenList[str]] = []

    def streamed(*arguments: str) -> int:
        ran.append(FrozenList(arguments[5:]))
        return int("--verify" in arguments)

    monkeypatch.setattr("checks.runtime.process.streamed", streamed)
    given = ("gate-all", "main", "--toolchains=node,rust")
    status, _, err = invoke(monkeypatch, capsysbinary, *given)
    verified = ("python", "release", "--verify", "checks")
    assert (status, ran) == (1, [("python", "release", "checks"), verified])
    assert err.splitlines() == [UNPROVEN, "checks gate-all: failed: checks"]


PROVEN = '{"status":"proven","missing":[],"checks":[],"suites":[]}'
MISSING = (
    '{"status":"missing","missing":[{"scope":"checks","unit":"mutation",'
    '"key":"-"}],"checks":["mutation"],"suites":[]}'
)


def printing(plan: str, status: int) -> ProcessResult:
    script = f"import sys; print({plan!r}); sys.exit({status})"
    return spawned(sys.executable, "-c", script)


def test_gate_all_verify_runs_nothing_and_names_each_unit_without_a_pass(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
) -> None:
    _ = (tmp_path / "checks.toml").write_text(DECLARED, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    asked: list[FrozenList[str]] = []

    def run(*arguments: str) -> ProcessResult:
        asked.append(FrozenList(arguments[5:]))
        missing = "--checks=mutation" in arguments
        return printing(MISSING if missing else PROVEN, int(missing))

    monkeypatch.setattr("checks.runtime.process.run", run)
    given = ("gate-all", "queue", "--verify")
    status, out, err = invoke(monkeypatch, capsysbinary, *given)
    assert (status, out) == (1, "")
    assert len(asked) == 3
    assert err.splitlines() == [
        "checks gate-all: no recorded pass for checks: mutation in checks",
        REPROVE,
    ]


def test_gate_all_verify_fails_a_plan_that_disagrees_with_its_status(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
) -> None:
    _ = (tmp_path / "checks.toml").write_text(DECLARED, encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    def run(*_: str) -> ProcessResult:
        return printing(PROVEN, 2)

    monkeypatch.setattr("checks.runtime.process.run", run)
    given = ("gate-all", "queue", "--verify")
    status, _, err = invoke(monkeypatch, capsysbinary, *given)
    assert status == 1
    assert "Verification plan disagrees" in err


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
    " `language`, `path`, `checks`, `toolchains`"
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
            f"{BAD_LISTS}toolchains = [1]",
            [
                f'checks.toml: part 1 checks {LIST} `checks = ["doc-links"]`',
                f'checks.toml: part 1 toolchains {LIST} `toolchains = ["node"]`',
            ],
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


def test_gate_outcome_lists_every_failed_part() -> None:
    declared_parts = parts(DECLARED).entries
    failed = gate_outcome(declared_parts, (1, 1))
    assert failed.lines == ("checks gate-all: failed: checks, .",)


def test_gate_outcome_needs_a_status_for_each_part() -> None:
    with pytest.raises(ValueError, match="zip"):
        _ = gate_outcome(parts(DECLARED).entries, (0,))
