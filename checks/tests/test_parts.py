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
    covered,
    gate_command,
    gate_outcome,
    load,
    matrix_entry,
    uncovered,
)
from checks.runtime.decoder import decode_toml, optional
from tests.helpers import (
    STANDARDS,
    assert_lines_name_the_fix,
    entry,
    load_suites,
)
from tests.helpers import load as load_exceptions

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


GATED = FrozenList((
    Part("python", "checks"),
    Part("rust", "rust/measure"),
    Part("typescript", "web"),
    Part("python", ".", FrozenList(("mode",))),
))


def test_uncovered_names_each_file_no_full_part_of_its_language_holds() -> None:
    paths = FrozenList((
        "checks/src/app.py",
        "checks/build.rs",
        "rust/measure/src/lib.rs",
        "rust/measurement/lib.rs",
        "web/a.ts",
        "web/b.tsx",
        "web/c.js",
        "web/d.mjs",
        "tools/run.py",
        "tools/view.tsx",
        "tools/old.js",
        "tools/new.mjs",
        "tools/main.ts",
        "README.md",
        "web/data.json",
    ))
    assert dict(uncovered(paths, GATED)) == {
        "checks/build.rs": "rust",
        "rust/measurement/lib.rs": "rust",
        "tools/run.py": "python",
        "tools/view.tsx": "typescript",
        "tools/old.js": "typescript",
        "tools/new.mjs": "typescript",
        "tools/main.ts": "typescript",
    }


def test_a_full_part_at_the_root_holds_every_file_of_its_language() -> None:
    paths = FrozenList(("a.py", "deep/b.py", "c.rs"))
    root = FrozenList((Part("python", "."),))
    assert dict(uncovered(paths, root)) == {"c.rs": "rust"}


def test_covered_names_the_fix_and_honours_exceptions() -> None:
    paths = FrozenList(("tools/run.py", "python/conftest.py", "checks/a.py"))
    found = covered(paths, GATED, load_exceptions(None))
    assert found.status == 1
    *lines, summary = found.lines
    fix = (
        "no python part of checks.toml gates it; fix: declare a `[[part]]`"
        ' with `language = "python"` and no `checks` whose `path` holds it,'
        " or move it into one"
    )
    assert lines == [
        f"{path}: {fix}" for path in ("tools/run.py", "python/conftest.py")
    ]
    assert summary == "Found 2 issues"
    excepted = load_exceptions(
        entry("tools/run.py", "parts") + entry("python/*.py", "parts")
    )
    assert covered(paths, GATED, excepted).status == 0


def test_covered_reports_an_exception_that_covers_no_finding() -> None:
    excepted = load_exceptions(entry("gone.py", "parts"))
    found = covered(FrozenList(("checks/a.py",)), GATED, excepted)
    assert found.status == 1
    stale, _ = found.lines
    assert stale.startswith("gone.py")
    assert "matches no finding" in stale
