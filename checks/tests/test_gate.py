import sys
from functools import partial
from importlib.metadata import EntryPoint, EntryPoints
from pathlib import Path

import pytest
from ordered.types import FrozenList, FrozenOrderedDict
from standards_testkit.fixes import (
    assert_lines_name_the_fix,
    assert_names_the_fix,
)
from standards_testkit.gates import at_pins, printing
from standards_testkit.helpers import STANDARDS, decode_json
from standards_testkit.runner import FakeGate, packaged

from checks.base.values import Verdict, required
from checks.cli import every, package_of
from checks.plan.declaration import Command, Unit
from checks.plan.results import RunResult, UnitResult
from checks.plan.tools import Tool, probe
from checks.runtime import pins as runtime_pins
from checks.runtime.git import git, resolved
from checks.runtime.pins import (
    RUNTIME,
    decode_pins,
    installed,
    python_folder,
    read_pins,
    standards,
    unpinned,
)
from checks.runtime.process import run
lazy from checks.base.sides import Language
lazy from checks.plan.selection import Mode
lazy from checks.runtime.pins import Pins
lazy from checks.runtime.process import ProcessResult

LANGUAGES: FrozenList[Language] = FrozenList(("python", "rust", "typescript"))
MEASURE = (
    "npm ci --prefix /s/packages/typescript/config/measure"
    " && npm install -g /s/packages/typescript/config/measure"
)
STRYKER = (
    "npm install -D @stryker-mutator/core@{} @stryker-mutator/vitest-runner@{}"
)
ABSENT = FrozenList(("no-such-program-of-checks",))


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("UV_PYTHON", "unset")
    monkeypatch.delenv("CI", raising=False)
    register(monkeypatch)
    return tmp_path


def register(monkeypatch: pytest.MonkeyPatch) -> None:
    packages = FrozenOrderedDict(
        (language, packaged(FakeGate(FrozenList(), language)))
        for language in LANGUAGES
    )
    monkeypatch.setattr("checks.cli.package_of", partial(required, packages))
    monkeypatch.setattr("checks.cli.languages", partial(FrozenList, packages))


def ran(project: Path, mode: Mode, *lines: str) -> int:
    part = ("[[part]]", 'language = "rust"', *lines)
    _ = (project / "checks.toml").write_text(
        "".join(f"{line}\n" for line in part), encoding="utf-8"
    )
    return every(mode, ())


def test_an_entry_point_that_is_no_package_stops_the_gate(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    at_pins(monkeypatch)
    point = EntryPoint("rust", "checks.gates.shared:SCC", "standards.languages")
    monkeypatch.setattr("checks.cli.package_of", package_of)
    monkeypatch.setattr("checks.cli.entry_points", partial(points, point))
    assert ran(project, "run", 'path = "."') == 2
    told = (
        ".: checks.gates.shared:SCC is no language package; fix:"
        " register a Package under standards.languages\n"
    )
    assert capsys.readouterr().err.startswith(told)


def points(point: EntryPoint, **_: str) -> EntryPoints:
    return EntryPoints((point,))


def declare(monkeypatch: pytest.MonkeyPatch, *units: Unit) -> None:
    at_pins(monkeypatch)
    declared = packaged(FakeGate(FrozenList(units), "rust"))
    packages = FrozenOrderedDict({"rust": declared})
    monkeypatch.setattr("checks.cli.package_of", partial(required, packages))
    monkeypatch.setattr("checks.cli.languages", partial(FrozenList, packages))


def test_the_gate_enters_the_project_and_runs_the_units_of_its_gate(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    script = "import os; print(os.getcwd(), os.environ['UV_PYTHON'])"
    declare(
        monkeypatch,
        Unit("format", "project", Verdict("failed", "unasked")),
        Unit(
            "lint",
            "project",
            Command(FrozenList((sys.executable, "-c", script))),
        ),
        Unit("types", "project", Verdict("skipped", "no uv.lock")),
    )
    (project / "part").mkdir()
    checks = 'checks = ["lint", "types"]'
    assert ran(project, "run", 'path = "part"', checks) == 0
    captured = capsys.readouterr()
    assert not captured.err
    first, second, closing, last = captured.out.splitlines()
    assert decode_json(last, RunResult).status == "passed"
    lint = decode_json(first, UnitResult)
    assert (lint.language, lint.unit, lint.status) == ("rust", "lint", "passed")
    assert lint.seconds is not None
    assert Path(lint.log or "").read_text(encoding="utf-8") == (
        f"{project / 'part'} {read_pins(STANDARDS).python}\n"
    )
    assert decode_json(second, UnitResult).status == "skipped"
    assert decode_json(closing, RunResult) == RunResult(
        "passed", [], str(Path(lint.log or "").parent)
    )


def test_a_failed_fast_check_stops_the_run_before_any_test(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    declare(
        monkeypatch,
        Unit("test", "project", Command(ABSENT)),
        Unit("mutation", "modules", Command(ABSENT)),
        Unit("rules", "project", Verdict("failed", "a finding", "fix it")),
    )
    assert ran(project, "run", 'path = "."') == 1
    first, last = capsys.readouterr().out.splitlines()
    assert decode_json(first, UnitResult).unit == "rules"
    assert decode_json(last, RunResult).status == "failed"


def test_run_fails_a_missing_tool_and_verify_names_the_check(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    declare(monkeypatch, Unit("lint", "project", Command(ABSENT)))
    _ = git(str(project), "init", "-q")
    _ = git(str(project), "commit", "-q", "--allow-empty", "-m", "first")
    assert ran(project, "run", 'path = "."') == 1
    failed, _ = capsys.readouterr().out.splitlines()
    assert decode_json(failed, UnitResult).status == "failed"
    assert ran(project, "verify", 'path = "."') == 1
    told = capsys.readouterr().err
    assert "no pass for lint in . at key " in told
    assert_names_the_fix(told)
    assert ran(project, "run", 'path = "."', 'checks = ["gone"]') == 2
    (closing,) = capsys.readouterr().out.splitlines()
    assert_lines_name_the_fix(decode_json(closing, RunResult).errors)


def test_the_pinned_python_is_found_through_uv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    link = tmp_path / "bin/python3"
    link.parent.mkdir()
    link.symlink_to(sys.executable)
    seen = FrozenList[str]()

    def finding(*arguments: str) -> ProcessResult:
        nonlocal seen
        seen += arguments
        return run(sys.executable, "-c", f"print({str(link)!r})")

    monkeypatch.setattr(runtime_pins, "run", finding)
    assert python_folder("3.15.2") == str(Path(sys.executable).resolve().parent)
    assert seen == ("uv", "python", "find", "--no-project", "3.15.2")


@pytest.mark.parametrize("found", [printing("no such python", 2), printing("")])
def test_a_pinned_python_uv_does_not_find_is_none(
    monkeypatch: pytest.MonkeyPatch, found: FrozenList[str]
) -> None:
    def finding(*_: str) -> ProcessResult:
        return run(*found)

    def unstarted(*_: str) -> ProcessResult:
        raise FileNotFoundError

    monkeypatch.setattr(runtime_pins, "run", finding)
    assert python_folder("3.15.2") is None
    monkeypatch.setattr(runtime_pins, "run", unstarted)
    assert python_folder("3.15.2") is None


@pytest.mark.usefixtures("project")
def test_a_version_mismatch_names_the_tool_the_pin_and_the_install_command(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def probe(*_: str) -> ProcessResult:
        return run(*printing("uv 0.0.1 (old)\nmore\n"))

    monkeypatch.setattr(runtime_pins, "run", probe)
    pin = required(read_pins(STANDARDS).versions, "UV")
    assert ran(Path.cwd(), "run", 'path = "."') == 2
    told = (
        f".: uv 0.0.1 (old) is not UV={pin} from {STANDARDS / 'tools.env'};"
        f" install it with: uv self update {pin}\n"
    )
    assert capsys.readouterr().err.startswith(told)


@pytest.mark.usefixtures("project")
def test_verifying_checks_no_installed_tool_against_its_pin(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def probe(*_: str) -> ProcessResult:
        return run(*printing("uv 0.0.1 (old)\n"))

    monkeypatch.setattr(runtime_pins, "run", probe)
    _ = ran(Path.cwd(), "verify", 'path = "."')
    assert "is not UV=" not in capsys.readouterr().err


@pytest.mark.usefixtures("project")
def test_the_probes_run_with_uv_python_at_the_pin(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    script = "import os; print(os.environ['UV_PYTHON'])"

    def probe(*_: str) -> ProcessResult:
        return run(sys.executable, "-c", script)

    monkeypatch.setattr(runtime_pins, "run", probe)
    pins = read_pins(STANDARDS)
    assert ran(Path.cwd(), "run", 'path = "."') == 2
    assert capsys.readouterr().err.startswith(f".: {pins.python} is not UV=")


@pytest.mark.usefixtures("project")
def test_tools_env_without_python_stops_the_gate(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def without_python(_: Path) -> Pins:
        return decode_pins("UV=1\n")

    monkeypatch.setattr("checks.cli.read_pins", without_python)
    assert ran(Path.cwd(), "run", 'path = "."') == 2
    assert capsys.readouterr().err.startswith(
        "checks run: tools.env pins no PYTHON"
    )


def test_the_standards_are_the_folder_holding_tools_env() -> None:
    pins = read_pins(STANDARDS)
    assert standards() == STANDARDS
    assert pins.python == pins.versions.get("PYTHON")


def test_a_probe_gives_the_first_line_the_tool_prints() -> None:
    tool = printing("tool 1.2.3\nbuilt today\n")
    assert FrozenList((installed(tool), installed(printing("")))) == (
        "tool 1.2.3",
        "",
    )


def test_a_tool_that_cannot_start_or_fails_is_not_installed() -> None:
    assert installed(ABSENT) is None
    assert installed(printing("error: no such command", 101)) is None


def test_the_first_tool_missing_or_off_its_pin_is_reported() -> None:
    pins = decode_pins("PYTHON=3.15.2\nUV=0.13.8\nNODE=26.13.1\n")
    declared = FrozenList((
        Tool("UV", ABSENT, "install uv"),
        Tool("PYTHON", printing("Python 3.15.2"), "install python {}"),
        Tool("NODE", printing("v22.0.0"), "install node {}"),
        Tool("UV", printing("uv 0.1.0"), "install uv {}"),
    ))
    home = Path("standards")
    source = home / "tools.env"
    assert unpinned(declared[1:2], pins, home) is None
    assert unpinned(declared, pins, home) == (
        f"nothing is not UV=0.13.8 from {source}; install it with: install uv"
    )
    assert unpinned(declared[1:], pins, home) == (
        f"v22.0.0 is not NODE=26.13.1 from {source}; install it"
        " with: install node 26.13.1"
    )


def test_a_probe_runs_with_the_pin_in_place_of_its_placeholder() -> None:
    pins = decode_pins("PYTHON=3.15.2\nRUST=nightly-2026-11-25\n")
    tool = Tool("RUST", FrozenList(("rustup", "which", "{}")), "install")
    assert probe(tool, pins.versions) == (
        "rustup",
        "which",
        "nightly-2026-11-25",
    )


def test_a_revision_resolves_to_its_commit(tmp_path: Path) -> None:
    directory = str(tmp_path)
    _ = git(directory, "init", "-q")
    assert resolved(directory, "HEAD") is None
    _ = git(directory, "commit", "-q", "--allow-empty", "-m", "first")
    head = git(directory, "rev-parse", "HEAD").stdout.strip()
    assert resolved(directory, "HEAD") == head
    assert resolved(directory, head[:12]) == head
    assert resolved(directory, "HEAD^{tree}") is None
    assert resolved(directory, "--all") is None


def test_every_runtime_tool_names_a_pin_of_tools_env() -> None:
    versions = read_pins(STANDARDS).versions
    assert all(tool.pin in versions for tool in RUNTIME)
    assert all(tool.version and tool.install for tool in RUNTIME)


def test_the_runtime_names_the_command_that_installs_each_tool() -> None:
    assert FrozenList(tool.install for tool in RUNTIME) == (
        "uv self update {}",
        "uv python install {}",
    )


def test_the_runtime_probes_each_tool_for_its_version() -> None:
    assert FrozenList(tool.version for tool in RUNTIME) == (
        ("uv", "--version"),
        ("uv", "run", "--no-project", "-q", "python", "-V"),
    )
