from collections.abc import Mapping
from dataclasses import field, replace
from functools import partial
from json import dumps
from pathlib import Path, PurePosixPath
from shutil import copytree
from typing import Final, final

import pytest
from checks.base.schema import EMPTY_MAPPING
from checks.base.values import Failed, Finding, Passed, Verdict
from checks.cli import languages
from checks.languages.shared import NO_UVX
from checks.plan.declaration import (
    Command,
    Context,
    Finished,
    Invocation,
    UnreadableError,
)
from checks.plan.selection import credited
from checks.plan.verdicts import NOT_STARTED
from checks.runtime.git import worktree
from standards_testkit import shells, verdicts
from standards_testkit.helpers import (
    NO_REPOSITORY,
    PINS,
    STANDARDS,
    decode_json,
    entry,
    ok,
)
from standards_testkit.shells import Faked, context, log
from standards_testkit.worktrees import committed, repository, track, write
from std.collections import FrozenList, FrozenOrderedDict
from std.record import record
from std.schema import JsonValue
lazy from checks.plan.declaration import Check

from standards_python.languages.python import (
    HOME,
    LANGUAGE,
    MUTMUT_DIFFS,
    NO_FORK,
    NO_LOCK,
    NO_UV,
    NOTHING_MATCHES,
    checks,
    locked,
)
from standards_python.languages.workspace import purity_inputs
from standards_python.rules.drift import PYTHON_STANDARD
from standards_python.rules.tool_config import RUFF_EXCLUDED

JUNIT_AT: Final = "--junitxml="
CONTRACT: Final = (
    '[[tool.importlinter.contracts]]\ntype = "layers"\n'
    'containers = ["{}"]\nlayers = ["shell", "core"]\n'
)
LOCKED: Final = (
    '[[package]]\nname = "lib"\n'
    'source = {{ git = "https://lib.invalid?rev={0}#{0}" }}\n'
)
MISSING: Final = FrozenList(("uv", "uvx"))
JUNIT: Final = """\
<?xml version="1.0" encoding="utf-8"?>
<testsuites><testsuite name="pytest">
<testcase classname="tests.test_a" name="test_passes" file="tests/test_a.py" line="0"/>
<testcase classname="tests.test_a" name="test_fails" file="tests/test_a.py" line="4">
<failure message="assert 1 == 2">trace</failure></testcase>
<testcase classname="" name="tests.test_b"><error message="collection failure"/></testcase>
</testsuite></testsuites>
"""
FAILED: Final = Verdict(
    status=Failed(),
    findings=FrozenList((
        Finding(
            rule="pytest:failure",
            message="tests.test_a::test_fails: assert 1 == 2",
            path=PurePosixPath("tests/test_a.py"),
            line=5,
        ),
        Finding(
            rule="pytest:error", message="tests.test_b: collection failure"
        ),
    )),
)
STATIC: Final = (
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
    "immutability",
    "purity",
    "structure",
    "guarded-vendor-calls",
    "unused",
    "unused-tests",
    "imports",
    "mutation",
    "duplication",
    "volume",
)


@final
@record
class Fake:
    status: int = 0
    probed: str = ""
    probe_status: int | None = None
    shown: str = ""
    found: str = ""
    report: str | None = ""
    test_status: int = 0
    report_status: int = 0
    fork_status: int = 0
    mutmut_status: int = 0
    says: str = ""
    mutants: Path | None = None
    meta: tuple[str, str] | None = None
    workspace: str = ""
    missing: FrozenList[str] = field(default_factory=FrozenList)

    def run(self, project: Path, invocation: Invocation) -> Finished:
        program, *arguments = invocation.argv
        if program in self.missing:
            return Finished(status=NOT_STARTED)
        with (project.parent / shells.CALLS).open(
            "a", encoding="utf-8"
        ) as seen:
            _ = seen.write(f"{dumps(invocation.argv, default=dict)}\n")
        given = " ".join(arguments)
        reports = (found for found in arguments if found.startswith(JUNIT_AT))
        if (path := next(reports, None)) and self.report is not None:
            _ = Path(path.removeprefix(JUNIT_AT)).write_text(
                self.report, encoding="utf-8"
            )
        if program == "uvx":
            return self.uvx(given)
        return self.uv(Path(invocation.cwd), given)

    def uvx(self, given: str) -> Finished:
        match given:
            case _ if "--show-files" in given:
                return Finished(
                    status=self.status, stdout=f"{self.shown}\n".encode()
                )
            case _ if "E501" in given:
                return Finished(status=self.status, stdout=self.found.encode())
            case _ if self.probe_status is not None:
                return Finished(
                    status=self.probe_status, stdout=self.probed.encode()
                )
            case _:
                return Finished(status=self.status, stdout=self.probed.encode())

    def uv(self, cwd: Path, given: str) -> Finished:
        match given:
            case _ if "sys.executable" in given:
                return Finished(status=0, stdout=b"/usr/bin/python3\n")
            case _ if "os.fork" in given:
                return Finished(status=self.fork_status)
            case _ if "mutmut run" in given or "do_not_mutate" in given:
                return self.mutated(cwd)
            case _ if "coverage report" in given:
                return Finished(status=self.report_status)
            case _ if given.startswith("workspace"):
                return Finished(status=0, stdout=self.workspace.encode())
            case _:
                return Finished(status=self.test_status)

    def mutated(self, cwd: Path) -> Finished:
        if self.mutants is not None:
            _ = copytree(self.mutants, cwd / "mutants", dirs_exist_ok=True)
        if self.meta is not None:
            path, text = self.meta
            write(
                cwd / "mutants", files=FrozenOrderedDict({f"{path}.meta": text})
            )
        says = f": {self.says}" if self.says else ""
        return Finished(
            status=self.mutmut_status, stdout=f"mutmut ran{says}\n".encode()
        )


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return repository(tmp_path)


def faked(project: Path, fake: Fake) -> Context:
    return context(project, tools=shells.faked(partial(fake.run, project)))


def calls(project: Path, program: str = "uvx") -> FrozenList[str]:
    seen = shells.recorded(project, name=shells.CALLS)
    argvs = (decode_json(line, schema=tuple[str, ...]) for line in seen)
    return FrozenList(
        " ".join(args) for name, *args in argvs if name == program
    )


def named(given: Context, name: str) -> Check:
    return next(found for found in checks(given) if found.name == name)


def ran(given: Context, check: str) -> Verdict:
    found = named(given, check)
    return verdicts.ran(found, given=given, selected=found.packages)


def test_the_python_language_is_declared() -> None:
    loaded = languages().get("python")
    assert loaded is not None
    assert ok(loaded()) is LANGUAGE
    assert LANGUAGE.language == "python"
    assert LANGUAGE.unready("home", pins=PINS) is None


def test_the_language_declares_its_checks_in_order(root: Path) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "src/a.py": "",
            "tests/test_a.py": "",
            "uv.lock": "",
            "pyproject.toml": "[tool.importlinter]\n",
        }),
    )
    declared = checks(context(root))
    assert FrozenList(found.name for found in declared) == STATIC
    sides = FrozenOrderedDict({
        found.name: found.side for found in declared if found.side
    })
    assert sides == FrozenOrderedDict({
        "unused": "sources",
        "unused-tests": "tests",
    })
    tools = FrozenOrderedDict({
        found.name: found.tools for found in declared if found.tools
    })
    assert tools == FrozenOrderedDict({
        "workflows": ("ACTIONLINT", "SHELLCHECK"),
        "format": ("RUFF",),
        "lint": ("RUFF",),
        "types": ("BASEDPYRIGHT",),
        "rules": ("AST_GREP",),
        "unused": ("VULTURE",),
        "unused-tests": ("VULTURE",),
        "imports": ("IMPORT_LINTER",),
        "volume": ("SCC",),
    })
    imports = named(context(root), "imports").run
    assert isinstance(imports, Command)
    assert imports.argv[:3] == ("uv", "run", "--frozen")


def test_a_project_without_a_lock_tests_or_contracts_declares_less(
    root: Path,
) -> None:
    write(root, files=FrozenOrderedDict({"a.py": "", ".importlinter": ""}))
    given = context(root)
    names = FrozenList(found.name for found in checks(given))
    assert "unused" in names
    assert "unused-tests" not in names
    assert named(given, "types").run == NO_LOCK
    assert named(given, "test").run == NO_LOCK
    assert named(given, "mutation").run == NO_LOCK
    imports = named(given, "imports").run
    assert isinstance(imports, Command)
    pin = PINS.IMPORT_LINTER
    assert imports.argv == (
        "uvx",
        "-q",
        "--from",
        f"import-linter=={pin}",
        "lint-imports",
    )
    (root / ".importlinter").unlink()
    assert "imports" not in FrozenList(found.name for found in checks(given))


def test_a_project_with_only_tests_declares_only_unused_tests(
    root: Path,
) -> None:
    write(root, files=FrozenOrderedDict({"tests/test_a.py": ""}))
    names = FrozenList(found.name for found in checks(context(root)))
    assert "unused" not in names
    assert "unused-tests" in names


def test_the_toolchain_is_the_uv_and_python_pins_whatever_is_installed(
    root: Path,
) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "pyproject.toml": '[project]\nname = "a"\nversion = "0"\n'
        }),
    )
    chain = LANGUAGE.toolchain(context(root))
    assert LANGUAGE.toolchain(faked(root, Fake(missing=MISSING))) == chain
    assert chain == (f"UV={PINS.UV} PYTHON={PINS.PYTHON}")
    assert not LANGUAGE.packages(context(root))
    generated = LANGUAGE.generated(context(root))
    assert generated is not None
    assert not generated


def test_a_workspace_member_is_locked_by_the_workspace_lock(root: Path) -> None:
    member = '[project]\nname = "a"\nversion = "0"\n'
    write(
        root,
        files=FrozenOrderedDict({
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["a"]\n',
            "uv.lock": "version = 1\n",
            "a/pyproject.toml": member,
        }),
    )
    given = faked(root / "a", Fake(workspace=f"{root}\n"))
    assert locked(given)
    first = LANGUAGE.generated(given)
    assert first
    write(root, files=FrozenOrderedDict({"uv.lock": "version = 2\n"}))
    assert LANGUAGE.generated(given) not in {first, None}


def test_a_project_outside_any_workspace_needs_its_own_lock(root: Path) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "pyproject.toml": '[project]\nname = "a"\nversion = "0"\n'
        }),
    )
    assert not locked(context(root))
    write(root, files=FrozenOrderedDict({"uv.lock": "version = 1\n"}))
    assert locked(context(root))
    generated = LANGUAGE.generated(context(root))
    assert generated is not None
    assert not generated


def test_format_checks_with_the_standard_config_and_the_exceptions(
    root: Path,
) -> None:
    write(root, files=FrozenOrderedDict({"a.py": ""}))
    fake = Fake()
    assert ran(faked(root, fake), "format") == Verdict(status=Passed())
    (call,) = calls(root)
    standard = f"{HOME}/{PYTHON_STANDARD}"
    ruff = f"-q ruff@{PINS.RUFF}"
    excepted = "lint.extend-per-file-ignores"
    configs = f"--config {standard} --config {RUFF_EXCLUDED}"
    assert call.startswith(f"{ruff} format {configs} --config {excepted}")
    assert call.endswith(" --check .")
    assert ran(faked(root, Fake(status=1)), "format") == Verdict(
        status=Failed()
    )
    assert ran(faked(root, Fake(missing=MISSING)), "format") == NO_UVX


def fixed(given: Context, check: str) -> Verdict:
    found = named(given, check)
    return verdicts.ran(replace(found, run=found.fix), given=given)


@pytest.mark.parametrize(
    ("check", "checking", "fixing"),
    FrozenList((
        ("format", " --check", ""),
        ("lint", " --output-format=json", " --fix"),
    )),
)
def test_a_fix_runs_ruff_as_its_check_does_with_the_fix_flag(
    root: Path, check: str, checking: str, fixing: str
) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "a.py": "",
            "exceptions.toml": entry("a.py", rule="E501"),
        }),
    )
    track(root / "exceptions.toml")
    given = faked(root, Fake(found="[]", shown=str(root / "a.py")))
    _ = ran(given, check)
    checked, *_ = calls(root)
    assert fixed(given, check) == Verdict(status=Passed())
    *_, written = calls(root)
    assert written == checked.replace(f"{checking} .", f"{fixing} .")
    assert "lint.extend-per-file-ignores" in written
    assert fixed(faked(root, Fake(status=2)), check) == Verdict(status=Failed())
    assert fixed(faked(root, Fake(missing=MISSING)), check) == NO_UVX


def ruff(path: Path, code: str | None, row: int) -> str:
    return dumps(
        FrozenList((
            FrozenOrderedDict({
                "code": code,
                "name": "line-too-long",
                "message": "Line too long",
                "filename": str(path),
                "location": FrozenOrderedDict({"row": row, "column": 1}),
            }),
        )),
        default=dict,
    )


def test_lint_reports_the_findings_of_ruff(root: Path) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "a.py": "",
            "pyproject.toml": "[tool.ruff]\n",
            "exceptions.toml": "",
        }),
    )
    track(root / "exceptions.toml")
    fake = Fake(status=1, probed=ruff(root / "a.py", "E501", 3))
    given = faked(root, fake)
    assert ran(given, "lint") == Verdict(
        status=Failed(),
        findings=FrozenList((
            Finding(
                rule="E501",
                message="Line too long",
                path=PurePosixPath("a.py"),
                line=3,
            ),
        )),
    )
    (call,) = calls(root)
    assert (
        f" check --config {RUFF_EXCLUDED} --config lint.extend-per-file-ignores"
        in call
    )
    assert call.endswith(" --output-format=json .")
    assert "a.py:3: E501 Line too long" in log(given, check="lint")


def test_lint_reports_an_exception_no_ruff_finding_needs(root: Path) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "a.py": "",
            "exceptions.toml": entry("a.py", rule="E501"),
        }),
    )
    track(root / "exceptions.toml")
    fake = Fake(found="[]", shown=str(root / "a.py"), probed="[]")
    verdict = ran(faked(root, fake), "lint")
    assert isinstance(verdict.status, Failed)
    (stale,) = verdict.findings
    assert (stale.rule, str(stale.path)) == ("ruff", "exceptions.toml")
    assert "matches no finding" in stale.message
    assert len(calls(root)) == 3
    found = replace(fake, probed=ruff(root / "a.py", "E501", 1))
    assert ran(faked(root, found), "lint") == Verdict(status=Passed())


def test_lint_fails_when_the_stale_exception_probe_cannot_run(
    root: Path,
) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "a.py": "",
            "exceptions.toml": entry("a.py", rule="E501"),
        }),
    )
    track(root / "exceptions.toml")
    fake = Fake(
        found="[]",
        shown=str(root / "a.py"),
        probed=ruff(root / "a.py", "E501", 1),
        probe_status=2,
    )
    assert ran(faked(root, fake), "lint") == Verdict(status=Failed())


def test_lint_fails_when_ruff_cannot_run(root: Path) -> None:
    write(root, files=FrozenOrderedDict({"a.py": ""}))
    assert ran(faked(root, Fake(status=2)), "lint") == Verdict(status=Failed())
    given = faked(root, Fake(probed="not json"))
    assert ran(given, "lint") == Verdict(status=Failed())
    assert log(given, check="lint").startswith("lint: ")
    assert ran(faked(root, Fake(missing=MISSING)), "lint") == NO_UVX


def test_types_reports_the_errors_basedpyright_found(root: Path) -> None:
    write(root, files=FrozenOrderedDict({"src/a.py": "", "uv.lock": ""}))
    diagnostics = FrozenList(
        FrozenOrderedDict({
            "file": str(root / "src/a.py"),
            "severity": severity,
            "message": "wrong",
            "rule": "reportArgumentType",
            "range": FrozenOrderedDict({
                "start": FrozenOrderedDict({"line": 4, "character": 0})
            }),
        })
        for severity in ("error", "information")
    )
    report = FrozenOrderedDict({
        "version": "1",
        "generalDiagnostics": diagnostics,
    })
    fake = Fake(status=1, probed=dumps(report, default=dict))
    given = faked(root, fake)
    assert ran(given, "types") == Verdict(
        status=Failed(),
        findings=FrozenList((
            Finding(
                rule="reportArgumentType",
                message="wrong",
                path=PurePosixPath("src/a.py"),
                line=5,
            ),
        )),
    )
    (call,) = calls(root)
    assert call == (
        f"-q basedpyright@{PINS.BASEDPYRIGHT} --project"
        f" {Path(given.logs).as_posix()} --pythonpath /usr/bin/python3"
        " --outputjson src/a.py"
    )
    config = decode_json(
        Path(given.logs, "pyrightconfig.json").read_text(encoding="utf-8"),
        schema=Mapping[str, JsonValue],
    )
    assert config.get("extraPaths") == [
        f"{root.as_posix()}/src",
        root.as_posix(),
    ]


def test_types_reads_a_config_the_project_keeps(root: Path) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "a.py": "",
            "uv.lock": "",
            "pyproject.toml": "[tool.basedpyright]\n",
        }),
    )
    fake = Fake(probed='{"generalDiagnostics": []}')
    assert ran(faked(root, fake), "types") == Verdict(status=Passed())
    (call,) = calls(root)
    assert " --project pyproject.toml " in call


def test_types_skips_without_uv_and_fails_when_its_environment_does(
    root: Path,
) -> None:
    write(root, files=FrozenOrderedDict({"a.py": "", "uv.lock": ""}))
    failing = context(root, tools=shells.faked(shells.printed(status=1)))
    assert ran(failing, "types") == Verdict(status=Failed())
    fake = Fake(missing=FrozenList(("uv",)))
    assert ran(faked(root, fake), "types") == NO_UV
    assert not calls(root)


def test_the_python_rules_run_in_process_and_report_findings(
    root: Path,
) -> None:
    write(root, files=FrozenOrderedDict({"src/a.py": "x = {1}\n"}))
    given = context(root)
    verdict = ran(given, "immutability")
    assert isinstance(verdict.status, Failed)
    (found,) = verdict.findings
    assert (found.rule, str(found.path), found.line) == (
        "IMM004",
        "src/a.py",
        1,
    )
    assert found.message in log(given, check="immutability")
    assert ran(given, "purity") == Verdict(status=Passed())
    assert ran(given, "structure") == Verdict(status=Passed())


def test_the_companion_skips_the_rules_that_point_to_it(root: Path) -> None:
    write(root, files=FrozenOrderedDict({"src/a.py": "x = {1}\n"}))
    assert isinstance(ran(context(root), "immutability").status, Failed)
    write(
        root,
        files=FrozenOrderedDict({
            "pyproject.toml": '[project]\nname = "std"\n'
        }),
    )
    assert ran(context(root), "immutability") == Verdict(status=Passed())


def test_an_adopter_cannot_declare_itself_the_companion(root: Path) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "src/a.py": "x = {1}\n",
            "pyproject.toml": (
                '[project]\nname = "app"\n[tool.standards]\ncompanion = true\n'
            ),
        }),
    )
    (found,) = ran(context(root), "immutability").findings
    assert (found.rule, str(found.path)) == ("IMM004", "src/a.py")


def test_purity_trusts_the_core_a_path_dependency_declares(root: Path) -> None:
    write(
        root.parent / "lib",
        files=FrozenOrderedDict({"pyproject.toml": CONTRACT.format("lib")}),
    )
    write(
        root,
        files=FrozenOrderedDict({
            "pyproject.toml": CONTRACT.format("app")
            + '[tool.uv.sources]\nlib = { path = "../lib" }\n',
            "src/app/core.py": "from lib.core import x\nimport lib.shell\n",
        }),
    )
    verdict = ran(context(root), "purity")
    assert [(found.rule, found.line) for found in verdict.findings] == [
        ("PUR001:lib.shell", 2)
    ]


def uv_cache(cache: Path) -> Faked:
    def run(invocation: Invocation) -> Finished:
        if tuple(invocation.argv) == ("uv", "cache", "dir"):
            return Finished(status=0, stdout=f"{cache}\n".encode())
        return Finished(status=1)

    return run


def test_purity_trusts_the_core_a_git_dependency_declares(root: Path) -> None:
    cache = root.parent / "cache"
    commit = committed(
        cache / "git-v1/db/lib",
        files=FrozenOrderedDict({"pyproject.toml": CONTRACT.format("lib")}),
    )
    write(
        root,
        files=FrozenOrderedDict({
            "pyproject.toml": CONTRACT.format("app")
            + '[tool.uv.sources]\nlib = { git = "https://lib.invalid" }\n',
            "uv.lock": LOCKED.format(commit),
            "src/app/core.py": "from lib.core import x\nimport lib.shell\n",
        }),
    )
    given = context(root, tools=shells.faked(uv_cache(cache)))
    verdict = ran(given, "purity")
    assert [(found.rule, found.line) for found in verdict.findings] == [
        ("PUR001:lib.shell", 2)
    ]
    pinned = purity_inputs(given)
    write(root, files=FrozenOrderedDict({"uv.lock": LOCKED.format("0" * 40)}))
    assert purity_inputs(given) != pinned
    assert ran(given, "purity") == Verdict(status=Failed())
    assert "git dependency `lib`: no pyproject.toml at 0000" in log(
        given, check="purity"
    )


def test_rules_with_no_python_files_passes_without_ast_grep(root: Path) -> None:
    given = faked(root, Fake(missing=MISSING))
    assert ran(given, "rules") == Verdict(status=Passed())


def test_rules_reports_what_ast_grep_matched(root: Path) -> None:
    write(root, files=FrozenOrderedDict({"a.py": "x = 1\n"}))
    match = FrozenOrderedDict({
        "file": "a.py",
        "range": FrozenOrderedDict({
            "start": FrozenOrderedDict({"line": 0, "column": 0}),
            "end": FrozenOrderedDict({"line": 0, "column": 5}),
        }),
        "ruleId": "for-range-len",
        "message": "use enumerate",
        "metadata": EMPTY_MAPPING,
    })
    fake = Fake(probed=f"{dumps(match, default=dict)}\n")
    verdict = ran(faked(root, fake), "rules")
    assert verdict.findings == (
        Finding(
            rule="for-range-len",
            message="use enumerate",
            path=PurePosixPath("a.py"),
            line=1,
        ),
    )
    (call,) = calls(root)
    assert call.endswith("--json=stream --include-metadata -- a.py")


def test_the_rules_fix_rewrites_each_file_no_exception_covers(
    root: Path,
) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "a.py": "",
            "b.py": "",
            "exceptions.toml": entry("b.py", rule="immutable-literals"),
        }),
    )
    track(root / "exceptions.toml")
    assert fixed(faked(root, Fake(status=1)), "rules") == Verdict(
        status=Passed()
    )
    everywhere, excepted = calls(root)
    assert " --update-all --filter " in everywhere
    assert "immutable-literals" not in everywhere
    assert everywhere.endswith("$ -- a.py b.py")
    assert excepted.endswith(
        "--update-all --filter ^(?:immutable\\-literals)$ -- a.py"
    )
    assert fixed(faked(root, Fake(status=2)), "rules") == Verdict(
        status=Failed()
    )
    assert fixed(faked(root, Fake(missing=MISSING)), "rules") == NO_UVX


def test_banned_runs_the_core_rules_over_the_core_alone(root: Path) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "pyproject.toml": (
                '[[tool.importlinter.contracts]]\ntype = "layers"\n'
                'containers = ["app"]\nlayers = ["shell", "core"]\n'
            ),
            "src/app/core.py": "",
            "src/app/shell.py": "",
        }),
    )
    fake = Fake()
    assert ran(faked(root, fake), "rules") == Verdict(status=Passed())
    everything, core = calls(root)
    assert everything.endswith("-- src/app/core.py src/app/shell.py")
    config = Path(HOME, "config/rules-core/sgconfig.yml").as_posix()
    assert f"--config {config} " in core
    assert core.endswith("-- src/app/core.py")


def test_unused_reports_what_vulture_found_on_its_side(root: Path) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "src/a.py": "def forgotten() -> None:\n    pass\n",
            "tests/test_a.py": "def test_a() -> None:\n    pass\n",
        }),
    )
    given = context(root)
    verdict = ran(given, "unused")
    assert isinstance(verdict.status, Failed)
    (found,) = verdict.findings
    assert (found.rule, str(found.path), found.line) == (
        "unused",
        "src/a.py",
        1,
    )
    assert "forgotten" in found.message
    assert ran(given, "unused-tests") == Verdict(status=Passed())


def unused_name(message: str) -> str:
    _, name, _ = message.split("'", 2)
    return name


def test_unused_counts_the_uses_of_the_packages_around_the_project(
    root: Path,
) -> None:
    sourced = '[tool.uv.sources]\napp = {{ path = "../app" }}\n{}'
    write(
        root,
        files=FrozenOrderedDict({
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
        }),
    )
    project = root / "app"
    given = Context(
        project=str(project),
        standards=str(STANDARDS),
        pins=PINS,
        snapshot=worktree(str(project)),
        logs=str(root.parent / "logs"),
    )
    verdict = ran(given, "unused")
    assert [unused_name(found.message) for found in verdict.findings] == [
        "only_tested",
        "run",
    ]
    assert ran(given, "unused-tests") == Verdict(status=Passed())


def test_test_reports_the_failures_of_the_junit_report(root: Path) -> None:
    write(root, files=FrozenOrderedDict({"tests/test_a.py": "", "uv.lock": ""}))
    fake = Fake(report=JUNIT, test_status=1)
    given = faked(root, fake)
    assert ran(given, "test") == FAILED
    (call,) = calls(root, "uv")
    report = Path(given.logs, "test.xml").as_posix()
    assert call == (
        "run --frozen -q python -m coverage run -m pytest -q -m "
        f" --junitxml={report} -o junit_family=xunit1"
    )
    passing = faked(root, replace(fake, test_status=0))
    assert ran(passing, "test") == Verdict(status=Passed())


def test_test_fails_when_the_junit_report_cannot_be_read(root: Path) -> None:
    write(root, files=FrozenOrderedDict({"tests/test_a.py": "", "uv.lock": ""}))
    fake = Fake(report="<testsuites>", test_status=2)
    given = faked(root, fake)
    assert ran(given, "test") == Verdict(status=Failed())
    assert "test: Invalid XML" in log(given, check="test")
    unreported = faked(root, replace(fake, report=None))
    assert ran(unreported, "test") == Verdict(status=Failed())
    assert ran(faked(root, Fake(missing=MISSING)), "test") == NO_UV


def test_test_measures_coverage_under_the_full_profile(root: Path) -> None:
    conftest = 'settings.register_profile(  "full", max_examples=1000)\n'
    write(
        root,
        files=FrozenOrderedDict({"uv.lock": "", "tests/conftest.py": conftest}),
    )
    fake = Fake()
    given = faked(root, fake)
    assert ran(given, "test") == Verdict(status=Passed())
    measure, report = calls(root, "uv")
    junit = Path(given.logs, "test.xml").as_posix()
    assert measure == (
        "run --frozen -q python -m coverage run -m pytest -q -m "
        f" --hypothesis-profile=full --junitxml={junit} -o junit_family=xunit1"
    )
    assert report == "run --frozen -q python -m coverage report"
    unmeasured = faked(root, Fake(report_status=2))
    assert ran(unmeasured, "test") == Verdict(status=Failed())


def test_test_reports_failures_without_a_coverage_report(root: Path) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "uv.lock": "",
            "tests/conftest.py": "import pytest\n",
            "tests/profiles_conftest.py": 'register_profile("full")\n',
        }),
    )
    fake = Fake(report=JUNIT, test_status=1)
    assert ran(faked(root, fake), "test") == FAILED
    (measure,) = calls(root, "uv")
    assert " -m  --junitxml=" in measure


def test_mutation_reports_the_mutants_that_survived(root: Path) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "uv.lock": "",
            "src/app/core.py": "",
            "mutants/old": "",
        }),
    )
    codes = FrozenOrderedDict({
        "app.core.x_f__mutmut_1": 0,
        "app.core.x_f__mutmut_2": 1,
    })
    fake = Fake(meta=("src/app/core.py", meta(codes)))
    given = faked(root, fake)
    survivor = Finding(
        rule="mutation",
        message="app.core.x_f__mutmut_1: survived",
        path=PurePosixPath("src/app/core.py"),
    )
    assert ran(given, "mutation") == Verdict(
        status=Failed(),
        findings=FrozenList((survivor,)),
        owned=FrozenOrderedDict({"src/app/core.py": FrozenList((survivor,))}),
    )
    assert not (root / "mutants/old").exists()
    assert calls(root, "uv") == (
        "run --frozen -q python -c import os; os.fork",
        (
            "run --frozen -q mutmut run --max-children 1 app.core.x_* app.core.x\u01c1*"
        ),
        f"run --frozen -q python -c {MUTMUT_DIFFS} src/app/core.py",
    )
    assert "mutmut ran" in log(given, check="mutation")
    assert "app.core.x_f__mutmut_1: survived" in log(given, check="mutation")
    assert "src/app/core.py: kill score 50%" in log(given, check="mutation")
    unmutated = replace(fake, meta=("src/app/core.py", meta(EMPTY_MAPPING)))
    assert ran(faked(root, unmutated), "mutation") == Verdict(
        status=Passed(),
        passed=FrozenList(("src/app/core.py",)),
        owned=FrozenOrderedDict({"src/app/core.py": FrozenList()}),
    )


def meta(codes: Mapping[str, int | None]) -> str:
    return dumps(FrozenOrderedDict({"exit_code_by_key": codes}), default=dict)


def test_mutation_credits_each_module_without_its_own_survivor(
    root: Path,
) -> None:
    core, other, clean = (f"src/app/core/{name}.py" for name in "abc")
    shell = "src/app/shell/io.py"
    write(
        root,
        files=FrozenOrderedDict({
            "uv.lock": "",
            "pyproject.toml": LAYERS,
            core: "",
            other: "",
            clean: "",
            shell: "",
            "exceptions.toml": entry(other, rule="mutation"),
            f"mocked/{core}.meta": meta(
                FrozenOrderedDict({
                    "app.core.a.x_f__mutmut_1": 0,
                    "app.core.a.x_f__mutmut_2": None,
                })
            ),
            f"mocked/{other}.meta": meta(
                FrozenOrderedDict({"app.core.b.x_g__mutmut_1": 1})
            ),
            f"mocked/{clean}.meta": meta(
                FrozenOrderedDict({"app.core.c.x_h__mutmut_1": 3})
            ),
        }),
    )
    track(root / "exceptions.toml")
    verdict = ran(faked(root, Fake(mutants=root / "mocked")), "mutation")
    survivor, unchecked, stale = verdict.findings
    assert (str(survivor.path), str(unchecked.path)) == (core, core)
    assert unchecked.message == "app.core.a.x_f__mutmut_2: not checked"
    assert stale.path == PurePosixPath("exceptions.toml")
    assert stale.message.startswith(f"exceptions.toml ({other}, mutation):")
    assert isinstance(verdict.status, Failed)
    assert verdict.passed == (clean, shell)
    assert verdict.owned == FrozenOrderedDict({
        core: FrozenList((survivor, unchecked)),
        other: FrozenList((stale,)),
        clean: FrozenList(),
        shell: FrozenList(),
    })
    assert credited(verdict, scope=clean) == Verdict(status=Passed())
    assert credited(verdict, scope=shell) == Verdict(status=Passed())
    assert credited(verdict, scope=core).findings == (survivor, unchecked)
    assert credited(verdict, scope=other).findings == (stale,)


REWORDED: Final = """\
--- src/app/core.py
+++ src/app/core.py
@@ -1,2 +1,2 @@
 def f():
-    return "a"
+    return "XXaXX"
"""


def test_mutation_leaves_reworded_mutants_out_of_the_score(root: Path) -> None:
    core = "src/app/core.py"
    key = "app.core.x_f__mutmut_1"
    write(
        root,
        files=FrozenOrderedDict({
            "uv.lock": "",
            core: "",
            f"mocked/{core}.meta": meta(FrozenOrderedDict({key: 0})),
            f"mocked/{core}.diffs": dumps(
                FrozenOrderedDict({key: REWORDED}), default=dict
            ),
        }),
    )
    given = faked(root, Fake(mutants=root / "mocked"))
    verdict = ran(given, "mutation")
    assert isinstance(verdict.status, Passed)
    assert "kill score 100% (0 of 0 counted mutants killed)" in log(
        given, check="mutation"
    )


LAYERS: Final = """\
[[tool.importlinter.contracts]]
type = "layers"
containers = ["app"]
layers = ["shell", "core"]
"""


def test_mutation_leaves_the_shell_unmutated(root: Path) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "uv.lock": "",
            "pyproject.toml": LAYERS,
            "src/app/core/model.py": "",
            "src/app/shell/[io].py": "",
            "src/app/__main__.py": "",
            "tests/test_app.py": "",
        }),
    )
    codes = meta(FrozenOrderedDict({"app.core.model.x_f__mutmut_1": 0}))
    fake = Fake(meta=("src/app/core/model.py", codes))
    verdict = ran(faked(root, fake), "mutation")
    assert verdict.findings == (
        Finding(
            rule="mutation",
            message="app.core.model.x_f__mutmut_1: survived",
            path=PurePosixPath("src/app/core/model.py"),
        ),
    )
    _, run, _ = calls(root, "uv")
    assert run.startswith("run --frozen -q python -c import sys; ")
    shell_last = (
        "src/app/__main__.py src/app/shell/[[]io].py -- --max-children 1"
        " app.__main__.x_*"
        " app.__main__.x\u01c1* app.core.model.x_* app.core.model.x\u01c1*"
        " app.shell.[io].x_* app.shell.[io].x\u01c1*"
    )
    assert run.endswith(shell_last)
    write(
        root,
        files=FrozenOrderedDict({"pyproject.toml": "[tool.importlinter\n"}),
    )
    assert ran(faked(root, Fake()), "mutation") == Verdict(status=Failed())


def test_mutation_is_skipped_without_fork_and_fails_when_mutmut_fails(
    root: Path,
) -> None:
    write(root, files=FrozenOrderedDict({"uv.lock": "", "src/a.py": ""}))
    failing = Fake(mutmut_status=1)
    assert ran(faked(root, failing), "mutation") == Verdict(status=Failed())
    unforked = faked(root, replace(failing, fork_status=1))
    assert ran(unforked, "mutation") == NO_FORK
    nothing = replace(failing, says=NOTHING_MATCHES.decode())
    assert ran(faked(root, nothing), "mutation") == Verdict(status=Passed())
    missing = faked(root, Fake(missing=MISSING))
    assert ran(missing, "mutation") == NO_UV


def test_mutation_runs_each_module_apart_in_the_mutants_of_its_run(
    root: Path, tmp_path: Path
) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "uv.lock": "",
            "src/a.py": "",
            "src/b.py": "",
            "mutants/old": "",
        }),
    )
    given = faked(root, Fake())
    found = named(given, "mutation")
    assert found.separate
    _ = verdicts.ran(found, given=given, selected=("src/a.py",))
    assert not (root / "mutants/old").exists()
    write(root, files=FrozenOrderedDict({"mutants/kept": ""}))
    _ = verdicts.ran(found, given=given, selected=("src/b.py",))
    assert (root / "mutants/kept").exists()
    later = context(
        root,
        logs=tmp_path / "later",
        tools=shells.faked(partial(Fake().run, root)),
    )
    (tmp_path / "later").mkdir()
    _ = verdicts.ran(found, given=later, selected=("src/a.py",))
    assert not (root / "mutants/kept").exists()


def test_mutation_judges_each_module_by_its_own_mutmut_run(root: Path) -> None:
    write(root, files=FrozenOrderedDict({"uv.lock": "", "src/a.py": ""}))
    nothing = Fake(mutmut_status=1, says=NOTHING_MATCHES.decode())
    assert ran(faked(root, nothing), "mutation") == Verdict(status=Passed())
    failing = Fake(mutmut_status=1)
    assert ran(faked(root, failing), "mutation") == Verdict(status=Failed())


LIBRARY: Final = "def helper():\n    return 1\n\n\ndef stale():\n    return 2\n"
USER: Final = "from app.library import helper\n\nhelper()\n\n\ndef dead():\n    return 3\n"
EXTRA: Final = "def never_called():\n    return 1\n"
ABLE: Final = """\
def test_never_called():
    return 1


class NeverTested:
    pass
"""
NOQA_IN_STRINGS: Final = """\
MARKER = "# noqa"


def quiet(marker: str = "# noqa") -> str:
    return marker
"""
IGNORED_ARGUMENTS: Final = """\
def handle(_event: int, _: int) -> int:
    return 1


_ = handle(1, 2)
"""
UNCOLLECTED_TESTS: Final = """\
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
        files=FrozenOrderedDict({
            "app/__init__.py": "",
            "app/library.py": LIBRARY,
            "app/user.py": USER,
            "exceptions.toml": entry("app/user.py", rule="unused"),
        }),
    )
    track(root / "exceptions.toml")
    verdict = swept(root)
    assert isinstance(verdict.status, Failed)
    (stale,) = found(verdict)
    assert stale.startswith("app/library.py:5 unused function 'stale'")


def test_no_finding_left_after_the_excepted_files_passes(root: Path) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "app/__init__.py": "",
            "app/library.py": LIBRARY,
            "app/user.py": USER,
            "exceptions.toml": entry("app/**", rule="unused"),
        }),
    )
    track(root / "exceptions.toml")
    assert swept(root) == Verdict(status=Passed())


def test_an_exception_for_both_sides_stays_live_while_either_finds_one(
    root: Path,
) -> None:
    tested = FrozenOrderedDict({
        "tests/test_a.py": "def _dead():\n    return 1\n"
    })
    write(
        root,
        files=FrozenOrderedDict({
            "src/app/a.py": "",
            **tested,
            "exceptions.toml": entry("**/*.py", rule="unused"),
        }),
    )
    track(root / "exceptions.toml")
    assert swept(root) == Verdict(status=Passed())
    assert swept(root, "unused-tests") == Verdict(status=Passed())
    write(root, files=FrozenOrderedDict({"tests/test_a.py": ""}))
    stale = swept(root)
    assert isinstance(stale.status, Failed)
    assert "exceptions.toml (**/*.py, unused): matches no finding" in log(
        context(root), check="unused"
    )
    assert swept(root, "unused-tests") == Verdict(status=Passed())


def test_a_project_s_vulture_config_does_not_relax_unused(root: Path) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "app/__init__.py": "",
            "app/library.py": LIBRARY,
            "app/user.py": "from app.library import helper\n\nhelper()\n",
            "pyproject.toml": '[tool.vulture]\nignore_names = ["stale"]\n',
        }),
    )
    (stale,) = found(swept(root))
    assert "'stale'" in stale


def test_unused_reads_an_untracked_file(root: Path) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "src/ordered/__init__.py": "",
            "src/ordered/extra.py": EXTRA.replace("never", "_never"),
        }),
    )
    (dead,) = found(swept(root))
    assert dead.startswith("src/ordered/extra.py:1 ")


def test_test_names_in_a_source_fail_unused_under_a_test_checkout(
    tmp_path: Path,
) -> None:
    (tmp_path / "test").mkdir()
    checkout = repository(tmp_path / "test")
    write(
        checkout,
        files=FrozenOrderedDict({
            "src/ordered/__init__.py": "",
            "src/ordered/able.py": ABLE,
        }),
    )
    assert len(found(swept(checkout))) == 2


def test_a_test_function_pytest_never_collects_fails_unused_tests(
    root: Path,
) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "tests/__init__.py": "",
            "tests/helpers.py": "def test_never_collected():\n    return 1\n",
        }),
    )
    (uncollected,) = found(swept(root, "unused-tests"))
    assert uncollected.startswith("tests/helpers.py:1 ")


def test_test_names_pytest_never_collects_fail_unused_tests(root: Path) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "tests/__init__.py": "",
            "tests/test_mod.py": UNCOLLECTED_TESTS,
        }),
    )
    assert len(found(swept(root, "unused-tests"))) == 4


def test_a_noqa_inside_a_string_hides_nothing_from_unused(root: Path) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "src/pkg/__init__.py": "",
            "src/pkg/extra.py": NOQA_IN_STRINGS,
        }),
    )
    assert len(found(swept(root))) == 2


def test_a_dead_private_variable_fails_unused(root: Path) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "src/pkg/__init__.py": "",
            "src/pkg/extra.py": "_DEAD = 1\n",
        }),
    )
    (dead,) = found(swept(root))
    assert "'_DEAD'" in dead


def test_an_underscore_argument_passes_unused(root: Path) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "src/pkg/__init__.py": "",
            "src/pkg/extra.py": IGNORED_ARGUMENTS,
        }),
    )
    assert swept(root) == Verdict(status=Passed())


def test_a_vulture_error_fails_the_unused_check(root: Path) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "app/__init__.py": "",
            "app/broken.py": "def (:\n",
            "exceptions.toml": entry("app/**", rule="unused"),
        }),
    )
    track(root / "exceptions.toml")
    verdict = swept(root)
    assert isinstance(verdict.status, Failed)
    assert not verdict.findings


def test_a_failed_ast_grep_reports_no_stale_exception(root: Path) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "a.py": "",
            "exceptions.toml": entry("a.py", rule="x"),
        }),
    )
    given = faked(root, Fake(status=2))
    assert ran(given, "rules") == Verdict(status=Failed())
    assert "matches no finding" not in log(given, check="rules")


def test_mutation_maps_each_test_and_module_to_the_modules_it_reaches(
    root: Path,
) -> None:
    write(
        root,
        files=FrozenOrderedDict({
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
        }),
    )
    given = context(root / "app")
    reach = named(given, "mutation").reached
    assert reach is not None
    assert reach(given) == FrozenOrderedDict({
        "tests/test_core.py": ("src/app/__init__.py", "src/app/core.py"),
        "tests/test_kit.py": ("src/app/__init__.py", "src/app/shell.py"),
        "src/app/__init__.py": ("src/app/__init__.py",),
        "src/app/core.py": ("src/app/core.py",),
        "src/app/shell.py": ("src/app/shell.py",),
    })
    assert reach(replace(given, snapshot=NO_REPOSITORY)) is None


def test_mutation_reach_refuses_a_file_that_is_not_utf8(root: Path) -> None:
    write(root, files=FrozenOrderedDict({"src/app/core.py": "X = 1\n"}))
    (root / "tests").mkdir()
    _ = (root / "tests" / "test_core.py").write_bytes(b"\xff\n")
    given = context(root)
    reach = named(given, "mutation").reached
    assert reach is not None
    with pytest.raises(UnreadableError, match=r"^tests/test_core\.py is not "):
        _ = reach(given)
