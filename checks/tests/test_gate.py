import sys
from dataclasses import replace
from functools import partial
from importlib.metadata import EntryPoint, EntryPoints
from pathlib import Path
lazy from collections.abc import Mapping, Sequence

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
from checks.cli import commanded_by, gate, main, package_of
from checks.plan.arguments import Arguments
from checks.plan.declaration import Command, Unit
from checks.plan.results import RunResult, UnitResult
from checks.plan.tools import Tool, probe
from checks.runtime import pins as runtime_pins
from checks.runtime.git import git, resolved
from checks.runtime.package import Subcommand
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
lazy from checks.plan.declaration import Context
lazy from checks.plan.results import Tier
lazy from checks.runtime.package import Write
lazy from checks.runtime.pins import Pins
lazy from checks.runtime.process import ProcessResult

LANGUAGES: FrozenList[Language] = FrozenList(("python", "rust", "typescript"))
PROVEN_PLAN = (
    '{"status": "proven", "missing": [], "checks": [], "suites": []}\n'
)
MEASURE = (
    "npm ci --prefix /s/packages/typescript/config/measure"
    " && npm install -g /s/packages/typescript/config/measure"
)
STRYKER = (
    "npm install -D @stryker-mutator/core@{} @stryker-mutator/vitest-runner@{}"
)
ABSENT = FrozenList(("no-such-program-of-checks",))


def arguments(language: Language, tier: Tier) -> Arguments:
    return Arguments(
        language=language,
        tier=tier,
        project=".",
        mode="run",
        lookup=True,
        checks=None,
        suite=None,
        suites=None,
        duplication_base=None,
    )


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


def rejected(capsys: pytest.CaptureFixture[str], *argv: str) -> str:
    with pytest.raises(SystemExit) as raised:
        _ = gate(argv)
    assert raised.value.code == 2
    captured = capsys.readouterr()
    assert not captured.out
    *_, last = captured.err.splitlines()
    return last


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (
            ("python", "--verify", "--no-cache"),
            "--verify reads the recorded passes, which --no-cache ignores",
        ),
        (
            ("python", "--no-cache", "--verify-plan"),
            "--verify reads the recorded passes, which --no-cache ignores",
        ),
        (
            ("rust", "--verify", "--affected"),
            "--verify and --affected are two dry runs; pick one",
        ),
        (
            ("typescript", "--duplication-base="),
            "--duplication-base needs a git revision",
        ),
        (
            ("python", "--duplication-base=HEAD"),
            "--duplication-base cannot resolve HEAD to a git commit",
        ),
        (("python", "commit", "step"), "more than one tier: commit step"),
        (("python", "a", "b"), "more than one project: a b"),
        (("python", "absent"), "absent is no project folder"),
        (("python", "--unknown"), "unrecognized arguments: --unknown"),
        (("python", "--ver"), "unrecognized arguments: --ver"),
    ],
)
@pytest.mark.usefixtures("project")
def test_each_rejection_exits_2_with_its_message(
    capsys: pytest.CaptureFixture[str], argv: FrozenList[str], message: str
) -> None:
    assert rejected(capsys, *argv) == f"checks gate: error: {message}"


@pytest.mark.usefixtures("project")
def test_a_language_outside_the_three_is_rejected(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert "invalid choice: 'go'" in rejected(capsys, "go")
    assert "language" in rejected(capsys)


def test_a_revision_that_resolves_is_accepted(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    declare(monkeypatch)
    _ = git(str(project), "init", "-q")
    _ = git(str(project), "commit", "-q", "--allow-empty", "-m", "first")
    assert gate(("rust", "--duplication-base=HEAD", "--no-cache")) == 0
    assert not capsys.readouterr().err


@pytest.mark.parametrize(
    ("argv", "environment"),
    [
        (("step",), {"CI": "true"}),
        (("release",), {}),
        (("step", "--verify"), {}),
        (("--verify-plan", "release"), {}),
        (("release", "--affected"), {}),
    ],
)
def test_step_and_release_run_anywhere_and_dry(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    argv: FrozenList[str],
    environment: Mapping[str, str],
) -> None:
    declare(monkeypatch)
    _ = git(str(project), "init", "-q")
    _ = git(str(project), "commit", "-q", "--allow-empty", "-m", "first")
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    status = gate(("rust", *argv))
    captured = capsys.readouterr()
    assert status == 0, captured
    if "--verify-plan" in argv:
        assert captured.out == PROVEN_PLAN
    elif "--affected" not in argv:
        assert captured.out.startswith('{"tier":')


def test_an_entry_point_that_is_no_package_stops_the_gate(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    at_pins(monkeypatch)
    point = EntryPoint("rust", "checks.gates.shared:SCC", "standards.languages")
    monkeypatch.setattr("checks.cli.package_of", package_of)
    monkeypatch.setattr("checks.cli.entry_points", partial(points, point))
    assert gate(("rust", str(project))) == 2
    assert capsys.readouterr().err == (
        "checks gate: checks.gates.shared:SCC is no language package; fix:"
        " register a Package under standards.languages\n"
    )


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
        Unit("format", "commit", "project", Verdict("failed", "unasked")),
        Unit(
            "lint",
            "commit",
            "project",
            Command(FrozenList((sys.executable, "-c", script))),
        ),
        Unit("types", "commit", "project", Verdict("skipped", "no uv.lock")),
    )
    (project / "part").mkdir()
    assert gate(("--checks=lint,types", "rust", "part", "--no-cache")) == 0
    assert Path.cwd() == project / "part"
    captured = capsys.readouterr()
    assert not captured.err
    first, second, last = captured.out.splitlines()
    lint = decode_json(first, UnitResult)
    assert (lint.language, lint.unit, lint.status) == ("rust", "lint", "passed")
    assert lint.seconds is not None
    assert Path(lint.log or "").read_text(encoding="utf-8") == (
        f"{project / 'part'} {read_pins(STANDARDS).python}\n"
    )
    assert decode_json(second, UnitResult).status == "skipped"
    closing = decode_json(last, RunResult)
    assert closing == RunResult(
        "commit", "passed", [], str(Path(lint.log or "").parent)
    )
    assert last.startswith('{"tier":"commit","status":"passed","errors":[],')


def based(context: Context, _: Sequence[str]) -> Verdict:
    return Verdict("failed", context.duplication_base)


def test_the_gate_hands_its_units_the_commit_of_the_duplication_base(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _ = git(str(project), "init", "-q")
    _ = git(str(project), "commit", "-q", "--allow-empty", "-m", "first")
    declare(monkeypatch, Unit("duplication", "commit", "project", based))
    assert gate(("rust", "--duplication-base=HEAD", "--no-cache")) == 1
    failed, _ = capsys.readouterr().out.splitlines()
    head = resolved(str(project), "HEAD")
    assert head is not None
    assert decode_json(failed, UnitResult).reason == head
    assert gate(("rust", "--no-cache")) == 1
    unbased, _ = capsys.readouterr().out.splitlines()
    assert decode_json(unbased, UnitResult).reason is None


@pytest.mark.usefixtures("project")
def test_the_gate_takes_ci_and_the_selection_from_its_caller(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    missing = Command(ABSENT)
    declare(monkeypatch, Unit("lint", "commit", "project", missing))
    monkeypatch.setenv("CI", "true")
    assert gate(("rust",)) == 1
    failed, _ = capsys.readouterr().out.splitlines()
    assert decode_json(failed, UnitResult).status == "failed"
    assert gate(("rust", "--verify")) == 1
    unproven, _ = capsys.readouterr().out.splitlines()
    assert decode_json(unproven, UnitResult).status == "unproven"
    assert gate(("rust", "--suite=one", "--suites=")) == 2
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
    assert gate(("python",)) == 2
    assert capsys.readouterr().err == (
        f"uv 0.0.1 (old) is not UV={pin} from {STANDARDS / 'tools.env'};"
        f" install it with: uv self update {pin}\n"
    )


@pytest.mark.usefixtures("project")
def test_verifying_checks_no_installed_tool_against_its_pin(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def probe(*_: str) -> ProcessResult:
        return run(*printing("uv 0.0.1 (old)\n"))

    monkeypatch.setattr(runtime_pins, "run", probe)
    _ = gate(("python", "--verify-plan"))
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
    assert gate(("python",)) == 2
    assert capsys.readouterr().err.startswith(f"{pins.python} is not UV=")


@pytest.mark.usefixtures("project")
def test_tools_env_without_python_stops_the_gate(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def without_python(_: Path) -> Pins:
        return decode_pins("UV=1\n")

    monkeypatch.setattr("checks.cli.read_pins", without_python)
    assert gate(("python",)) == 2
    assert capsys.readouterr().err.startswith(
        "checks gate: tools.env pins no PYTHON"
    )


@pytest.mark.usefixtures("project")
def test_main_hands_gate_its_arguments(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["checks", "gate", "python", "--nope"])
    with pytest.raises(SystemExit) as raised:
        _ = main()
    assert raised.value.code == 2
    assert "unrecognized arguments: --nope" in capsys.readouterr().err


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


@pytest.mark.usefixtures("project")
def test_the_gate_plans_and_lists_without_running(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    declare(monkeypatch, Unit("lint", "commit", "project", Command(ABSENT)))
    assert gate(("rust", "--verify-plan")) == 2
    captured = capsys.readouterr()
    assert captured.out == (
        '{"status": "error", "missing": [], "checks": [], "suites": []}\n'
    )
    assert_names_the_fix(captured.err)
    assert gate(("rust", "--affected", "release")) == 0
    listed = capsys.readouterr()
    assert (listed.out, listed.err) == ("", "")


def echoed(given: Sequence[str], out: Write, err: Write) -> int:
    _ = out(f"out {' '.join(given)}\n")
    _ = err("err\n")
    return 3


def test_a_language_package_adds_its_own_subcommand(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fixture = replace(
        packaged(FakeGate(FrozenList(), "rust")),
        commands=FrozenList((Subcommand("echo", "repeat", echoed),)),
    )
    packages = FrozenOrderedDict({"rust": fixture})
    monkeypatch.setattr("checks.cli.package_of", partial(required, packages))
    monkeypatch.setattr("checks.cli.languages", partial(FrozenList, packages))
    assert commanded_by(("echo", "a", "--b")) == 3
    told = capsys.readouterr()
    assert (told.out, told.err) == ("out a --b\n", "err\n")
    with pytest.raises(SystemExit):
        _ = commanded_by(("--help",))
    assert "echo" in capsys.readouterr().out
