import json
from collections.abc import Mapping
from pathlib import Path

import pytest
from ordered import FrozenList

from checks.base.decoding import JsonValue, decode_json
from checks.base.values import Finding, required
from checks.cli import GATES
from checks.gates.python import GATE, NO_FORK, NO_LOCK, NO_UV, units
from checks.gates.shared import NO_UVX
from checks.plan.declaration import Command, Context, Verdict
from checks.plan.units import pins_of
from checks.runtime.git import worktree
from tests.helpers import STANDARDS, entry
from tests.test_shared import repository, write
lazy from checks.plan.declaration import Unit

PINS = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
UVX = """\
#!/bin/sh
printf '%s\\n' "$*" >>"$CALLS"
case "$*" in
*--show-files*) printf '%s\\n' "$SHOWN" ;;
*E501*) printf '%s' "$FOUND" ;;
*) printf '%s' "$PROBED"; exit "${PROBE_STATUS:-${STATUS:-0}}" ;;
esac
exit "${STATUS:-0}"
"""
UV = """\
#!/bin/sh
printf '%s\\n' "$*" >>"$UV_CALLS"
case "$*" in
*sys.executable*) echo /usr/bin/python3; exit 0 ;;
*os.fork*) exit "${FORK_STATUS:-0}" ;;
*"mutmut run"*) echo "mutmut ran"; exit "${MUTMUT_STATUS:-0}" ;;
*"mutmut results"*) printf '%s' "$RESULTS"; exit 0 ;;
*"coverage report"*) exit "${REPORT_STATUS:-0}" ;;
esac
for argument; do
	case $argument in
	--junitxml=*) [ "$REPORT" = none ] ||
		printf '%s' "$REPORT" >"${argument#--junitxml=}" ;;
	esac
done
exit "${TEST_STATUS:-0}"
"""
JUNIT = """\
<?xml version="1.0" encoding="utf-8"?>
<testsuites><testsuite name="pytest">
<testcase classname="tests.test_a" name="test_passes" file="tests/test_a.py" line="0"/>
<testcase classname="tests.test_a" name="test_fails" file="tests/test_a.py" line="4">
<failure message="assert 1 == 2">trace</failure></testcase>
<testcase classname="" name="tests.test_b"><error message="collection failure"/></testcase>
</testsuite></testsuites>
"""
FAILED = Verdict(
    "failed",
    findings=FrozenList((
        Finding(
            "pytest:failure",
            "tests.test_a::test_fails: assert 1 == 2",
            "tests/test_a.py",
            5,
        ),
        Finding("pytest:error", "tests.test_b: collection failure"),
    )),
)
STATIC = (
    "exceptions",
    "workflows",
    "doc-links",
    "glossary",
    "mode",
    "format",
    "lint",
    "types",
    "test",
    "test-release",
    "immutability",
    "purity",
    "slop",
    "structure",
    "unused",
    "unused-tests",
    "imports",
    "mutation",
    "duplication",
    "volume",
)


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    work = repository(tmp_path, monkeypatch)
    monkeypatch.chdir(work)
    return work


@pytest.fixture
def tools(root: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = root.parent / "bin"
    write(folder, {"uvx": UVX, "uv": UV})
    (folder / "uvx").chmod(0o755)
    (folder / "uv").chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}:/usr/bin:/bin")
    monkeypatch.setenv("CALLS", str(root.parent / "calls"))
    monkeypatch.setenv("UV_CALLS", str(root.parent / "uv-calls"))
    for name in ("SHOWN", "FOUND", "PROBED", "REPORT", "RESULTS"):
        monkeypatch.setenv(name, "")
    return root


def context(project: Path) -> Context:
    return Context(
        str(project),
        str(STANDARDS),
        PINS,
        worktree(str(project)),
        str(project.parent / "logs"),
    )


def unit(given: Context, check: str) -> Unit:
    return next(found for found in units(given) if found.check == check)


def ran(given: Context, check: str) -> Verdict:
    match unit(given, check).run:
        case Command() as command:
            raise AssertionError(command)
        case Verdict() as verdict:
            return verdict
        case step:
            return step(given, FrozenList())


def calls(project: Path) -> FrozenList[str]:
    return FrozenList(
        (project.parent / "calls").read_text(encoding="utf-8").splitlines()
    )


def test_the_python_gate_is_declared() -> None:
    assert required(GATES, "python") is GATE
    assert GATE.language == "python"


def test_the_gate_declares_its_units_in_the_bash_gate_order(root: Path) -> None:
    write(
        root,
        {
            "src/a.py": "",
            "tests/test_a.py": "",
            "uv.lock": "",
            "pyproject.toml": "[tool.importlinter]\n",
        },
    )
    declared = units(context(root))
    assert tuple(found.check for found in declared) == STATIC
    sides = {found.check: found.side for found in declared if found.side}
    assert sides == {"unused": "sources", "unused-tests": "tests"}
    tools = {found.check: found.tools for found in declared if found.tools}
    assert tools == {
        "workflows": ("ACTIONLINT", "SHELLCHECK"),
        "format": ("RUFF",),
        "lint": ("RUFF",),
        "types": ("BASEDPYRIGHT",),
        "slop": ("AST_GREP",),
        "unused": ("VULTURE",),
        "unused-tests": ("VULTURE",),
        "imports": ("IMPORT_LINTER",),
        "volume": ("SCC",),
    }
    imports = unit(context(root), "imports").run
    assert isinstance(imports, Command)
    assert imports.argv[:3] == ("uv", "run", "--frozen")
    tiers = {
        found.check: (found.tier, found.last)
        for found in declared
        if (found.tier, found.last) != ("commit", "release")
    }
    assert tiers == {
        "test": ("step", "step"),
        "test-release": ("release", "release"),
        "mutation": ("release", "release"),
        "duplication": ("release", "release"),
        "volume": ("release", "release"),
    }


def test_a_project_without_a_lock_tests_or_contracts_declares_less(
    root: Path,
) -> None:
    write(root, {"a.py": "", ".importlinter": ""})
    given = context(root)
    names = FrozenList(found.check for found in units(given))
    assert "unused" in names
    assert "unused-tests" not in names
    assert unit(given, "types").run == NO_LOCK
    assert unit(given, "test").run == NO_LOCK
    assert unit(given, "test").last == "release"
    assert unit(given, "mutation").run == NO_LOCK
    assert "test-release" not in names
    imports = unit(given, "imports").run
    assert isinstance(imports, Command)
    pin = required(PINS, "IMPORT_LINTER")
    assert imports.argv == (
        "uvx",
        "-q",
        "--from",
        f"import-linter=={pin}",
        "lint-imports",
    )
    (root / ".importlinter").unlink()
    assert "imports" not in FrozenList(found.check for found in units(given))


def test_a_project_with_only_tests_declares_only_unused_tests(
    root: Path,
) -> None:
    write(root, {"tests/test_a.py": ""})
    names = FrozenList(found.check for found in units(context(root)))
    assert "unused" not in names
    assert "unused-tests" in names


def test_the_toolchain_names_uv_and_the_project_python(root: Path) -> None:
    write(root, {"pyproject.toml": '[project]\nname = "a"\nversion = "0"\n'})
    chain = GATE.toolchain(context(root))
    assert chain.startswith("uv ")
    assert chain.endswith(f" Python {required(PINS, 'PYTHON')}")
    assert not GATE.packages(context(root))
    generated = GATE.generated(context(root))
    assert generated is not None
    assert not generated


def test_format_checks_with_the_standard_config_and_the_exceptions(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tools, {"a.py": ""})
    given = context(tools)
    assert ran(given, "format") == Verdict("passed")
    (call,) = calls(tools)
    standard = (STANDARDS / "python/pyproject.toml").as_posix()
    ruff = f"-q ruff@{required(PINS, 'RUFF')}"
    excepted = "lint.extend-per-file-ignores"
    assert call.startswith(
        f"{ruff} format --config {standard} --config {excepted}"
    )
    assert call.endswith(" --check .")
    monkeypatch.setenv("STATUS", "1")
    assert ran(given, "format") == Verdict("failed")
    monkeypatch.setenv("PATH", str(tools / "nowhere"))
    assert ran(given, "format") == NO_UVX


def ruff(path: Path, code: str | None, row: int) -> str:
    return json.dumps([
        {
            "code": code,
            "name": "line-too-long",
            "message": "Line too long",
            "filename": str(path),
            "location": {"row": row, "column": 1},
        }
    ])


def test_lint_reports_the_findings_of_ruff(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(
        tools,
        {"a.py": "", "pyproject.toml": "[tool.ruff]\n", "exceptions.toml": ""},
    )
    monkeypatch.setenv("PROBED", ruff(tools / "a.py", "E501", 3))
    monkeypatch.setenv("STATUS", "1")
    given = context(tools)
    assert ran(given, "lint") == Verdict(
        "failed",
        findings=FrozenList((Finding("E501", "Line too long", "a.py", 3),)),
    )
    (call,) = calls(tools)
    assert " check --config lint.extend-per-file-ignores" in call
    assert call.endswith(" --output-format=json .")
    assert "a.py:3: E501 Line too long" in log(given, "lint")


def log(given: Context, check: str) -> str:
    return Path(given.logs, f"{check}.log").read_text(encoding="utf-8")


def test_lint_reports_an_exception_no_ruff_finding_needs(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tools, {"a.py": "", "exceptions.toml": entry("a.py", "E501")})
    monkeypatch.setenv("FOUND", "[]")
    monkeypatch.setenv("SHOWN", str(tools / "a.py"))
    monkeypatch.setenv("PROBED", "[]")
    given = context(tools)
    verdict = ran(given, "lint")
    assert verdict.status == "failed"
    (stale,) = verdict.findings
    assert (stale.rule, stale.path) == ("ruff", "exceptions.toml")
    assert "matches no finding" in stale.message
    assert len(calls(tools)) == 3
    monkeypatch.setenv("PROBED", ruff(tools / "a.py", "E501", 1))
    assert ran(given, "lint") == Verdict("passed")


def test_lint_fails_when_the_stale_exception_probe_cannot_run(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tools, {"a.py": "", "exceptions.toml": entry("a.py", "E501")})
    monkeypatch.setenv("FOUND", "[]")
    monkeypatch.setenv("SHOWN", str(tools / "a.py"))
    monkeypatch.setenv("PROBED", ruff(tools / "a.py", "E501", 1))
    monkeypatch.setenv("PROBE_STATUS", "2")
    assert ran(context(tools), "lint") == Verdict("failed")


def test_lint_fails_when_ruff_cannot_run(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tools, {"a.py": ""})
    monkeypatch.setenv("STATUS", "2")
    given = context(tools)
    assert ran(given, "lint") == Verdict("failed")
    monkeypatch.setenv("STATUS", "0")
    monkeypatch.setenv("PROBED", "not json")
    assert ran(given, "lint") == Verdict("failed")
    assert log(given, "lint").startswith("lint: ")
    monkeypatch.setenv("PATH", str(tools / "nowhere"))
    assert ran(given, "lint") == NO_UVX


def test_types_reports_the_errors_basedpyright_found(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tools, {"src/a.py": "", "uv.lock": ""})
    diagnostics = [
        {
            "file": str(tools / "src/a.py"),
            "severity": severity,
            "message": "wrong",
            "rule": "reportArgumentType",
            "range": {"start": {"line": 4, "character": 0}},
        }
        for severity in ("error", "information")
    ]
    report = {"version": "1", "generalDiagnostics": diagnostics}
    monkeypatch.setenv("PROBED", json.dumps(report))
    monkeypatch.setenv("STATUS", "1")
    given = context(tools)
    assert ran(given, "types") == Verdict(
        "failed",
        findings=FrozenList((
            Finding("reportArgumentType", "wrong", "src/a.py", 5),
        )),
    )
    (call,) = calls(tools)
    assert call == (
        f"-q basedpyright@{required(PINS, 'BASEDPYRIGHT')} --project"
        f" {Path(given.logs).as_posix()} --pythonpath /usr/bin/python3"
        " --outputjson src/a.py"
    )
    config = decode_json(
        Path(given.logs, "pyrightconfig.json").read_text(encoding="utf-8"),
        Mapping[str, JsonValue],
    )
    assert config.get("extraPaths") == [
        f"{tools.as_posix()}/src",
        tools.as_posix(),
    ]


def test_types_reads_a_config_the_project_keeps(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(
        tools,
        {"a.py": "", "uv.lock": "", "pyproject.toml": "[tool.basedpyright]\n"},
    )
    monkeypatch.setenv("PROBED", '{"generalDiagnostics": []}')
    assert ran(context(tools), "types") == Verdict("passed")
    (call,) = calls(tools)
    assert " --project pyproject.toml " in call


def test_types_skips_without_uv_and_fails_when_its_environment_does(
    tools: Path,
) -> None:
    write(tools, {"a.py": "", "uv.lock": ""})
    given = context(tools)
    _ = (tools.parent / "bin/uv").write_text(
        "#!/bin/sh\nexit 1\n", encoding="utf-8"
    )
    assert ran(given, "types") == Verdict("failed")
    (tools.parent / "bin/uv").unlink()
    assert ran(given, "types") == NO_UV
    assert not (tools.parent / "calls").exists()


def test_the_python_rules_run_in_process_and_report_findings(
    root: Path,
) -> None:
    write(
        root,
        {
            "src/a.py": (
                "from dataclasses import dataclass\n\n\n@dataclass\nclass A:\n"
                "    x: int\n"
            )
        },
    )
    given = context(root)
    verdict = ran(given, "immutability")
    assert verdict.status == "failed"
    (found,) = verdict.findings
    assert (found.rule, found.path, found.line) == ("IMM001", "src/a.py", 4)
    assert found.message in log(given, "immutability")
    assert ran(given, "purity") == Verdict("passed")
    assert ran(given, "structure") == Verdict("passed")


def test_slop_with_no_python_files_passes_without_ast_grep(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tools / "nowhere"))
    assert ran(context(tools), "slop") == Verdict("passed")


def test_slop_reports_what_ast_grep_matched(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tools, {"a.py": "x = 1\n"})
    match = {
        "file": "a.py",
        "range": {"start": {"line": 0, "column": 0}},
        "ruleId": "for-range-len",
        "message": "use enumerate",
        "metadata": {},
    }
    monkeypatch.setenv("PROBED", f"{json.dumps(match)}\n")
    verdict = ran(context(tools), "slop")
    assert verdict.findings == (
        Finding("slop:for-range-len", "use enumerate", "a.py", 1),
    )
    (call,) = calls(tools)
    assert call.endswith("--json=stream --include-metadata -- a.py")


def test_unused_reports_what_vulture_found_on_its_side(root: Path) -> None:
    write(
        root,
        {
            "src/a.py": "def forgotten() -> None:\n    pass\n",
            "tests/test_a.py": "def test_a() -> None:\n    pass\n",
        },
    )
    given = context(root)
    verdict = ran(given, "unused")
    assert verdict.status == "failed"
    (found,) = verdict.findings
    assert (found.rule, found.path, found.line) == ("unused", "src/a.py", 1)
    assert "forgotten" in found.message
    assert ran(given, "unused-tests") == Verdict("passed")


def uv_calls(project: Path) -> FrozenList[str]:
    return FrozenList(
        (project.parent / "uv-calls").read_text(encoding="utf-8").splitlines()
    )


def test_test_reports_the_failures_of_the_junit_report(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tools, {"tests/test_a.py": "", "uv.lock": ""})
    monkeypatch.setenv("REPORT", JUNIT)
    monkeypatch.setenv("TEST_STATUS", "1")
    given = context(tools)
    assert ran(given, "test") == FAILED
    (call,) = uv_calls(tools)
    report = Path(given.logs, "test.xml").as_posix()
    assert call == (
        "run --frozen -q python -m pytest -q"
        f" --junitxml={report} -o junit_family=xunit1"
    )
    monkeypatch.setenv("TEST_STATUS", "0")
    assert ran(given, "test") == Verdict("passed")


def test_test_fails_when_the_junit_report_cannot_be_read(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tools, {"tests/test_a.py": "", "uv.lock": ""})
    monkeypatch.setenv("REPORT", "<testsuites>")
    monkeypatch.setenv("TEST_STATUS", "2")
    given = context(tools)
    assert ran(given, "test") == Verdict("failed")
    assert "test: Invalid XML" in log(given, "test")
    monkeypatch.setenv("REPORT", "none")
    assert ran(given, "test") == Verdict("failed")
    monkeypatch.setenv("PATH", str(tools / "nowhere"))
    assert ran(given, "test") == NO_UV


def test_test_release_measures_coverage_under_the_full_profile(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    conftest = 'settings.register_profile(  "full", max_examples=1000)\n'
    write(tools, {"uv.lock": "", "tests/conftest.py": conftest})
    given = context(tools)
    assert ran(given, "test-release") == Verdict("passed")
    measure, report = uv_calls(tools)
    junit = Path(given.logs, "test-release.xml").as_posix()
    assert measure == (
        "run --frozen -q python -m coverage run -m pytest -q -m "
        f" --hypothesis-profile=full --junitxml={junit} -o junit_family=xunit1"
    )
    assert report == "run --frozen -q python -m coverage report"
    monkeypatch.setenv("REPORT_STATUS", "2")
    assert ran(given, "test-release") == Verdict("failed")


def test_test_release_reports_failures_without_a_coverage_report(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(
        tools,
        {
            "uv.lock": "",
            "tests/conftest.py": "import pytest\n",
            "tests/profiles_conftest.py": 'register_profile("full")\n',
        },
    )
    monkeypatch.setenv("REPORT", JUNIT)
    monkeypatch.setenv("TEST_STATUS", "1")
    assert ran(context(tools), "test-release") == FAILED
    (measure,) = uv_calls(tools)
    assert " -m  --junitxml=" in measure


def test_mutation_reports_the_mutants_that_survived(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tools, {"uv.lock": "", "src/app/core.py": "", "mutants/old": ""})
    monkeypatch.setenv("RESULTS", "    app.core.f__mutmut_1: survived\n")
    given = context(tools)
    assert ran(given, "mutation") == Verdict(
        "failed",
        findings=FrozenList((
            Finding("mutation", "app.core.f__mutmut_1: survived"),
        )),
    )
    assert not (tools / "mutants").exists()
    assert uv_calls(tools) == (
        "run --frozen -q python -c import os; os.fork",
        "run --frozen -q mutmut run",
        "run --frozen -q mutmut results",
    )
    assert "mutmut ran" in log(given, "mutation")
    assert "app.core.f__mutmut_1: survived" in log(given, "mutation")
    monkeypatch.setenv("RESULTS", "")
    assert ran(given, "mutation") == Verdict("passed")


def test_mutation_is_skipped_without_fork_and_fails_when_mutmut_fails(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tools, {"uv.lock": "", "src/a.py": ""})
    given = context(tools)
    monkeypatch.setenv("MUTMUT_STATUS", "1")
    assert ran(given, "mutation") == Verdict("failed")
    monkeypatch.setenv("FORK_STATUS", "1")
    assert ran(given, "mutation") == NO_FORK
    monkeypatch.setenv("PATH", str(tools / "nowhere"))
    assert ran(given, "mutation") == NO_UV
