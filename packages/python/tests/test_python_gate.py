import json
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

import pytest
from checks.base.schema import JsonValue
from checks.base.values import Finding, Verdict, required
from checks.cli import languages, package_of
from checks.gates.shared import NO_UVX
from checks.plan.declaration import Command, Context
from checks.plan.selection import credited
from checks.runtime.git import worktree
from ordered.types import FrozenList, FrozenOrderedDict
from standards_testkit import gates, verdicts
from standards_testkit.gates import PINS, calls, context, log
from standards_testkit.helpers import STANDARDS, decode_json, entry
from standards_testkit.worktrees import repository, write
lazy from checks.plan.declaration import Unit

from standards_python.gates.python import (
    HOME,
    LANGUAGE,
    MUTMUT_DIFFS,
    NO_FORK,
    NO_LOCK,
    NO_UV,
    locked,
    units,
)
from standards_python.rules.drift import PYTHON_STANDARD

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
*"mutmut run"* | *do_not_mutate*)
	[ -z "$MUTANTS" ] || cp -R "$MUTANTS" mutants
	if [ -n "$META_PATH" ]; then
		mkdir -p "$(dirname "mutants/$META_PATH")"
		printf '%s' "$META" >"mutants/$META_PATH.meta"
	fi
	echo "mutmut ran${MUTMUT_SAYS:+: $MUTMUT_SAYS}"; exit "${MUTMUT_STATUS:-0}" ;;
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
    "rules",
    "workflows",
    "doc-links",
    "glossary",
    "markdown",
    "mode",
    "parts",
    "format",
    "lint",
    "types",
    "test",
    "test-release",
    "immutability",
    "purity",
    "shell",
    "shell-share",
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
    return gates.entered(tmp_path, monkeypatch)


@pytest.fixture
def tools(root: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    _ = gates.stubbed(root, monkeypatch, {"uvx": UVX, "uv": UV})
    monkeypatch.setenv("CALLS", str(root.parent / "calls"))
    monkeypatch.setenv("UV_CALLS", str(root.parent / "uv-calls"))
    for name in (
        "SHOWN",
        "FOUND",
        "PROBED",
        "REPORT",
        "MUTMUT_SAYS",
        "MUTANTS",
    ):
        monkeypatch.setenv(name, "")
    return root


def unit(given: Context, check: str) -> Unit:
    return next(found for found in units(given) if found.check == check)


def ran(given: Context, check: str) -> Verdict:
    found = unit(given, check)
    return verdicts.ran(found, given, found.packages)


def test_the_python_gate_is_declared() -> None:
    assert "python" in languages()
    assert package_of("python") is LANGUAGE
    assert LANGUAGE.language == "python"
    assert LANGUAGE.unready("home", PINS) is None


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
    assert sides == {
        "shell": "sources",
        "shell-share": "sources",
        "unused": "sources",
        "unused-tests": "tests",
    }
    tools = {found.check: found.tools for found in declared if found.tools}
    assert tools == {
        "workflows": ("ACTIONLINT", "SHELLCHECK"),
        "format": ("RUFF",),
        "lint": ("RUFF",),
        "types": ("BASEDPYRIGHT",),
        "rules": ("AST_GREP",),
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


def test_the_toolchain_is_the_uv_and_python_pins_whatever_is_installed(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(root, {"pyproject.toml": '[project]\nname = "a"\nversion = "0"\n'})
    chain = LANGUAGE.toolchain(context(root))
    monkeypatch.setenv("PATH", str(root / "nowhere"))
    assert LANGUAGE.toolchain(context(root)) == chain
    assert chain == (
        f"UV={required(PINS, 'UV')} PYTHON={required(PINS, 'PYTHON')}"
    )
    assert not LANGUAGE.packages(context(root))
    generated = LANGUAGE.generated(context(root))
    assert generated is not None
    assert not generated


def test_a_workspace_member_is_locked_by_the_workspace_lock(root: Path) -> None:
    member = '[project]\nname = "a"\nversion = "0"\n'
    write(
        root,
        {
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["a"]\n',
            "uv.lock": "version = 1\n",
            "a/pyproject.toml": member,
        },
    )
    given = context(root / "a")
    assert locked(given)
    first = LANGUAGE.generated(given)
    assert first
    write(root, {"uv.lock": "version = 2\n"})
    assert LANGUAGE.generated(given) not in {first, None}


def test_a_project_outside_any_workspace_needs_its_own_lock(root: Path) -> None:
    write(root, {"pyproject.toml": '[project]\nname = "a"\nversion = "0"\n'})
    assert not locked(context(root))
    write(root, {"uv.lock": "version = 1\n"})
    assert locked(context(root))
    generated = LANGUAGE.generated(context(root))
    assert generated is not None
    assert not generated


def test_format_checks_with_the_standard_config_and_the_exceptions(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tools, {"a.py": ""})
    given = context(tools)
    assert ran(given, "format") == Verdict("passed")
    (call,) = calls(tools)
    standard = f"{HOME}/{PYTHON_STANDARD}"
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


def test_purity_trusts_the_core_a_path_dependency_declares(root: Path) -> None:
    contract = (
        '[[tool.importlinter.contracts]]\ntype = "layers"\n'
        'containers = ["{}"]\nlayers = ["shell", "core"]\n'
    )
    write(root.parent / "lib", {"pyproject.toml": contract.format("lib")})
    write(
        root,
        {
            "pyproject.toml": contract.format("app")
            + '[tool.uv.sources]\nlib = { path = "../lib" }\n',
            "src/app/core.py": "from lib.core import x\nimport lib.shell\n",
        },
    )
    verdict = ran(context(root), "purity")
    assert [(found.rule, found.line) for found in verdict.findings] == [
        ("PUR001:lib.shell", 2)
    ]


def test_rules_with_no_python_files_passes_without_ast_grep(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tools / "nowhere"))
    assert ran(context(tools), "rules") == Verdict("passed")


def test_rules_reports_what_ast_grep_matched(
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
    verdict = ran(context(tools), "rules")
    assert verdict.findings == (
        Finding("for-range-len", "use enumerate", "a.py", 1),
    )
    (call,) = calls(tools)
    assert call.endswith("--json=stream --include-metadata -- a.py")


def test_banned_runs_the_core_rules_over_the_core_alone(tools: Path) -> None:
    write(
        tools,
        {
            "pyproject.toml": (
                '[[tool.importlinter.contracts]]\ntype = "layers"\n'
                'containers = ["app"]\nlayers = ["shell", "core"]\n'
            ),
            "src/app/core.py": "",
            "src/app/shell.py": "",
        },
    )
    assert ran(context(tools), "rules") == Verdict("passed")
    everything, core = calls(tools)
    assert everything.endswith("-- src/app/core.py src/app/shell.py")
    config = Path(HOME, "config/rules-core/sgconfig.yml").as_posix()
    assert f"--config {config} " in core
    assert core.endswith("-- src/app/core.py")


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


def unused_name(message: str) -> str:
    _, name, _ = message.split("'", 2)
    return name


def test_unused_counts_the_uses_of_the_packages_around_the_project(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sourced = '[tool.uv.sources]\napp = {{ path = "../app" }}\n{}'
    write(
        root,
        {
            "app/pyproject.toml": (
                '[project]\nname = "app"\n'
                '[project.entry-points.plugins]\nmain = "app.entry:LOADED"\n'
            ),
            "app/src/app/__init__.py": "",
            "app/src/app/api.py": (
                "def served() -> None: ...\n"
                "def tested() -> None: ...\n"
                "def only_tested() -> None: ...\n"
            ),
            "app/src/app/entry.py": "LOADED = 1\n",
            "app/tests/test_api.py": (
                "class Double:\n    def called(self) -> None: ...\n\n\n"
                "def test_double() -> None:\n    assert Double()\n"
            ),
            "app/src/app/runner.py": "def run(x: object) -> None:\n    x.called()\n",
            "user/pyproject.toml": sourced.format(
                '[project]\nname = "user"\ndependencies = ["app>=1"]\n'
            ),
            "user/src/user/run.py": "from app.api import served\nserved()\n",
            "user/tests/test_run.py": (
                "from app.api import only_tested\nonly_tested()\n"
            ),
            "helper/pyproject.toml": sourced.format(
                '[dependency-groups]\ndev = ["app", {include-group = "x"}]\n'
            ),
            "helper/tests/test_h.py": "from app.api import tested\ntested()\n",
        },
    )
    project = root / "app"
    monkeypatch.chdir(project)
    given = Context(
        str(project),
        str(STANDARDS),
        PINS,
        worktree(str(project)),
        str(root.parent / "logs"),
    )
    verdict = ran(given, "unused")
    assert [unused_name(found.message) for found in verdict.findings] == [
        "only_tested",
        "run",
    ]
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
    codes = {"app.core.x_f__mutmut_1": 0, "app.core.x_f__mutmut_2": 1}
    monkeypatch.setenv("META_PATH", "src/app/core.py")
    monkeypatch.setenv("META", json.dumps({"exit_code_by_key": codes}))
    given = context(tools)
    survivor = Finding(
        "mutation", "app.core.x_f__mutmut_1: survived", "src/app/core.py"
    )
    assert ran(given, "mutation") == Verdict(
        "failed",
        findings=FrozenList((survivor,)),
        owned=FrozenOrderedDict({"src/app/core.py": FrozenList((survivor,))}),
    )
    assert not (tools / "mutants/old").exists()
    assert uv_calls(tools) == (
        "run --frozen -q python -c import os; os.fork",
        "run --frozen -q mutmut run app.core.x_* app.core.x\u01c1*",
        f"run --frozen -q python -c {MUTMUT_DIFFS} src/app/core.py",
    )
    assert "mutmut ran" in log(given, "mutation")
    assert "app.core.x_f__mutmut_1: survived" in log(given, "mutation")
    assert "src/app/core.py: kill score 50%" in log(given, "mutation")
    monkeypatch.setenv("META", json.dumps({"exit_code_by_key": {}}))
    assert ran(given, "mutation") == Verdict(
        "passed",
        passed=FrozenList(("src/app/core.py",)),
        owned=FrozenOrderedDict({"src/app/core.py": FrozenList()}),
    )


def meta(codes: Mapping[str, int | None]) -> str:
    return json.dumps({"exit_code_by_key": codes})


def test_mutation_credits_each_module_without_its_own_survivor(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, other, clean = (f"src/app/core/{name}.py" for name in "abc")
    shell = "src/app/shell/io.py"
    write(
        tools,
        {
            "uv.lock": "",
            "pyproject.toml": LAYERS,
            core: "",
            other: "",
            clean: "",
            shell: "",
            "exceptions.toml": entry(other, "mutation"),
            f"mocked/{core}.meta": meta({
                "app.core.a.x_f__mutmut_1": 0,
                "app.core.a.x_f__mutmut_2": None,
            }),
            f"mocked/{other}.meta": meta({"app.core.b.x_g__mutmut_1": 1}),
            f"mocked/{clean}.meta": meta({"app.core.c.x_h__mutmut_1": 3}),
        },
    )
    monkeypatch.setenv("MUTANTS", str(tools / "mocked"))
    verdict = ran(context(tools), "mutation")
    survivor, unchecked, stale = verdict.findings
    assert (survivor.path, unchecked.path) == (core, core)
    assert unchecked.message == "app.core.a.x_f__mutmut_2: not checked"
    assert stale.path == "exceptions.toml"
    assert stale.message.startswith(f"exceptions.toml ({other}, mutation):")
    assert verdict.status == "failed"
    assert verdict.passed == (clean, shell)
    assert verdict.owned == FrozenOrderedDict({
        core: FrozenList((survivor, unchecked)),
        other: FrozenList((stale,)),
        clean: FrozenList(),
        shell: FrozenList(),
    })
    assert credited(verdict, clean) == Verdict("passed")
    assert credited(verdict, shell) == Verdict("passed")
    assert credited(verdict, core).findings == (survivor, unchecked)
    assert credited(verdict, other).findings == (stale,)


REWORDED = """\
--- src/app/core.py
+++ src/app/core.py
@@ -1,2 +1,2 @@
 def f():
-    return "a"
+    return "XXaXX"
"""


def test_mutation_leaves_reworded_mutants_out_of_the_score(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    core = "src/app/core.py"
    key = "app.core.x_f__mutmut_1"
    write(
        tools,
        {
            "uv.lock": "",
            core: "",
            f"mocked/{core}.meta": meta({key: 0}),
            f"mocked/{core}.diffs": json.dumps({key: REWORDED}),
        },
    )
    monkeypatch.setenv("MUTANTS", str(tools / "mocked"))
    given = context(tools)
    verdict = ran(given, "mutation")
    assert verdict.status == "passed"
    assert "kill score 100% (0 of 0 counted mutants killed)" in log(
        given, "mutation"
    )


LAYERS = """\
[[tool.importlinter.contracts]]
type = "layers"
containers = ["app"]
layers = ["shell", "core"]
"""


def test_mutation_leaves_the_shell_unmutated(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(
        tools,
        {
            "uv.lock": "",
            "pyproject.toml": LAYERS,
            "src/app/core/model.py": "",
            "src/app/shell/[io].py": "",
            "src/app/__main__.py": "",
            "tests/test_app.py": "",
        },
    )
    monkeypatch.setenv("META_PATH", "src/app/core/model.py")
    monkeypatch.setenv(
        "META",
        json.dumps({"exit_code_by_key": {"app.core.model.x_f__mutmut_1": 0}}),
    )
    verdict = ran(context(tools), "mutation")
    assert verdict.findings == (
        Finding(
            "mutation",
            "app.core.model.x_f__mutmut_1: survived",
            "src/app/core/model.py",
        ),
    )
    _, run, _ = uv_calls(tools)
    assert run.startswith("run --frozen -q python -c import sys; ")
    shell_last = (
        "src/app/__main__.py src/app/shell/[[]io].py -- app.__main__.x_*"
        " app.__main__.x\u01c1* app.core.model.x_* app.core.model.x\u01c1*"
        " app.shell.[io].x_* app.shell.[io].x\u01c1*"
    )
    assert run.endswith(shell_last)
    write(tools, {"pyproject.toml": "[tool.importlinter\n"})
    assert ran(context(tools), "mutation") == Verdict("failed")


def test_the_shell_units_judge_the_decisions_outside_the_core(
    root: Path,
) -> None:
    thick = "def run(a, b, c):\n    return a or b or c if c else a and b\n"
    write(
        root,
        {
            "pyproject.toml": LAYERS,
            "src/app/shell/cli.py": thick,
            "src/app/core/model.py": "def f(a):\n    return a or 1\n" * 20,
            "tests/test_app.py": thick,
        },
    )
    given = context(root)
    assert ran(given, "shell").status == "failed"
    assert "the shell function `run` makes 3 decisions" in log(given, "shell")
    assert ran(given, "shell-share") == Verdict("passed")
    assert "shell makes 3 of 23 decisions" in log(given, "shell-share")
    write(root, {"exceptions.toml": entry("src/app/shell/cli.py", "shell")})
    assert ran(given, "shell") == Verdict("passed")
    write(root, {"pyproject.toml": ""})
    assert ran(given, "shell") == Verdict(
        "failed",
        findings=FrozenList((
            Finding(
                "stale-exception",
                (
                    "(src/app/shell/cli.py, shell) matches no finding; fix:"
                    " remove the entry"
                ),
                "exceptions.toml",
            ),
        )),
    )
    assert "matches no finding" in log(given, "shell")


def test_mutation_is_skipped_without_fork_and_fails_when_mutmut_fails(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tools, {"uv.lock": "", "src/a.py": ""})
    given = context(tools)
    monkeypatch.setenv("MUTMUT_STATUS", "1")
    assert ran(given, "mutation") == Verdict("failed")
    monkeypatch.setenv("FORK_STATUS", "1")
    assert ran(given, "mutation") == NO_FORK
    monkeypatch.setenv("FORK_STATUS", "0")
    monkeypatch.setenv("MUTMUT_STATUS", "1")
    monkeypatch.setenv(
        "MUTMUT_SAYS", "Filtered for specific mutants, but nothing matches"
    )
    assert ran(given, "mutation") == Verdict("passed")
    monkeypatch.setenv("MUTMUT_SAYS", "")
    monkeypatch.setenv("PATH", str(tools / "nowhere"))
    assert ran(given, "mutation") == NO_UV


LIBRARY = "def helper():\n    return 1\n\n\ndef stale():\n    return 2\n"
USER = "from app.library import helper\n\nhelper()\n\n\ndef dead():\n    return 3\n"
EXTRA = "def never_called():\n    return 1\n"
ABLE = """\
def test_never_called():
    return 1


class NeverTested:
    pass
"""
NOQA_IN_STRINGS = """\
MARKER = "# noqa"


def quiet(marker: str = "# noqa") -> str:
    return marker
"""
IGNORED_ARGUMENTS = """\
def handle(_event: int, _: int) -> int:
    return 1


_ = handle(1, 2)
"""
UNCOLLECTED_TESTS = """\
class Helper:
    def test_method(self):
        pass


def outer():
    def test_inner():
        pass
"""


def swept(project: Path, check: str = "unused") -> Verdict:
    return ran(context(project), check)


def found(verdict: Verdict) -> FrozenList[str]:
    return FrozenList(
        f"{finding.path}:{finding.line} {finding.message}"
        for finding in verdict.findings
    )


def test_vulture_reads_the_uses_in_a_file_excepted_from_unused(
    root: Path,
) -> None:
    write(
        root,
        {
            "app/__init__.py": "",
            "app/library.py": LIBRARY,
            "app/user.py": USER,
            "exceptions.toml": entry("app/user.py", "unused"),
        },
    )
    verdict = swept(root)
    assert verdict.status == "failed"
    (stale,) = found(verdict)
    assert stale.startswith("app/library.py:5 unused function 'stale'")


def test_no_finding_left_after_the_excepted_files_passes(root: Path) -> None:
    write(
        root,
        {
            "app/__init__.py": "",
            "app/library.py": LIBRARY,
            "app/user.py": USER,
            "exceptions.toml": entry("app/**", "unused"),
        },
    )
    assert swept(root) == Verdict("passed")


def test_an_exception_for_both_sides_stays_live_while_either_finds_one(
    root: Path,
) -> None:
    tested = {"tests/test_a.py": "def _dead():\n    return 1\n"}
    write(
        root,
        {
            "src/app/a.py": "",
            **tested,
            "exceptions.toml": entry("**/*.py", "unused"),
        },
    )
    assert swept(root) == Verdict("passed")
    assert swept(root, "unused-tests") == Verdict("passed")
    write(root, {"tests/test_a.py": ""})
    stale = swept(root)
    assert stale.status == "failed"
    assert "exceptions.toml (**/*.py, unused): matches no finding" in log(
        context(root), "unused"
    )
    assert swept(root, "unused-tests") == Verdict("passed")


def test_a_project_s_vulture_config_does_not_relax_unused(root: Path) -> None:
    write(
        root,
        {
            "app/__init__.py": "",
            "app/library.py": LIBRARY,
            "app/user.py": "from app.library import helper\n\nhelper()\n",
            "pyproject.toml": '[tool.vulture]\nignore_names = ["stale"]\n',
        },
    )
    (stale,) = found(swept(root))
    assert "'stale'" in stale


def test_unused_reads_an_untracked_file(root: Path) -> None:
    write(
        root,
        {
            "src/ordered/__init__.py": "",
            "src/ordered/extra.py": EXTRA.replace("never", "_never"),
        },
    )
    (dead,) = found(swept(root))
    assert dead.startswith("src/ordered/extra.py:1 ")


def test_test_names_in_a_source_fail_unused_under_a_test_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkout = repository(tmp_path / "test", monkeypatch)
    monkeypatch.chdir(checkout)
    write(
        checkout, {"src/ordered/__init__.py": "", "src/ordered/able.py": ABLE}
    )
    assert len(found(swept(checkout))) == 2


def test_a_test_function_pytest_never_collects_fails_unused_tests(
    root: Path,
) -> None:
    write(
        root,
        {
            "tests/__init__.py": "",
            "tests/helpers.py": "def test_never_collected():\n    return 1\n",
        },
    )
    (uncollected,) = found(swept(root, "unused-tests"))
    assert uncollected.startswith("tests/helpers.py:1 ")


def test_test_names_pytest_never_collects_fail_unused_tests(root: Path) -> None:
    write(
        root, {"tests/__init__.py": "", "tests/test_mod.py": UNCOLLECTED_TESTS}
    )
    assert len(found(swept(root, "unused-tests"))) == 4


def test_a_noqa_inside_a_string_hides_nothing_from_unused(root: Path) -> None:
    write(
        root, {"src/pkg/__init__.py": "", "src/pkg/extra.py": NOQA_IN_STRINGS}
    )
    assert len(found(swept(root))) == 2


def test_a_dead_private_variable_fails_unused(root: Path) -> None:
    write(root, {"src/pkg/__init__.py": "", "src/pkg/extra.py": "_DEAD = 1\n"})
    (dead,) = found(swept(root))
    assert "'_DEAD'" in dead


def test_an_underscore_argument_passes_unused(root: Path) -> None:
    write(
        root, {"src/pkg/__init__.py": "", "src/pkg/extra.py": IGNORED_ARGUMENTS}
    )
    assert swept(root) == Verdict("passed")


def test_a_vulture_error_fails_the_unused_unit(root: Path) -> None:
    write(
        root,
        {
            "app/__init__.py": "",
            "app/broken.py": "def (:\n",
            "exceptions.toml": entry("app/**", "unused"),
        },
    )
    verdict = swept(root)
    assert verdict.status == "failed"
    assert not verdict.findings


def test_a_failed_ast_grep_reports_no_stale_exception(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tools, {"a.py": "", "exceptions.toml": entry("a.py", "x")})
    monkeypatch.setenv("STATUS", "2")
    given = context(tools)
    assert ran(given, "rules") == Verdict("failed")
    assert "matches no finding" not in log(given, "rules")


def test_mutation_maps_each_test_to_the_modules_it_reaches(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(
        root,
        {
            "kit/pyproject.toml": '[project]\nname = "kit"\n',
            "kit/src/kit/__init__.py": "from app import shell\n",
            "app/pyproject.toml": (
                '[project]\nname = "app"\ndependencies = ["kit"]\n'
                '[tool.uv.sources]\nkit = { path = "../kit" }\n'
            ),
            "app/src/app/__init__.py": "",
            "app/src/app/core.py": "X = 1\n",
            "app/src/app/shell.py": "Y = 2\n",
            "app/tests/test_core.py": "from app.core import X\n",
            "app/tests/test_kit.py": "import kit\n",
            "app/tests/test_cli.py": "import subprocess\n",
        },
    )
    project = root / "app"
    monkeypatch.chdir(project)
    given = context(project)
    reach = unit(given, "mutation").reached
    assert reach is not None
    assert reach(given) == {
        "tests/test_core.py": ("src/app/__init__.py", "src/app/core.py"),
        "tests/test_kit.py": ("src/app/__init__.py", "src/app/shell.py"),
    }
    assert reach(replace(given, snapshot=None)) is None


def test_mutation_reach_is_unknown_when_a_file_is_not_utf8(root: Path) -> None:
    write(root, {"src/app/core.py": "X = 1\n"})
    (root / "tests").mkdir()
    _ = (root / "tests" / "test_core.py").write_bytes(b"\xff\n")
    given = context(root)
    reach = unit(given, "mutation").reached
    assert reach is not None
    assert reach(given) is None
