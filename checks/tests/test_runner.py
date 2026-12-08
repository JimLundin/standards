import os
import sys
from dataclasses import dataclass, field, replace
from functools import partial
from itertools import count
from pathlib import Path
lazy from collections.abc import Callable, Mapping, Sequence

import pygit2
import pytest
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet
from standards_rust.gates.rust import read_metadata
from standards_rust.rules.attribution import Evidence, passed
from standards_testkit.fixes import assert_lines_name_the_fix
from standards_testkit.helpers import decode_json, entry
from standards_typescript.gates.typescript import candidate_inputs

from checks.base.git_index import File, project
from checks.base.sides import LANGUAGES
from checks.base.values import Finding, Verdict, required
from checks.gates.shared import mode
from checks.plan.declaration import Command, Sources, Unit
from checks.plan.results import RunResult, UnitResult
from checks.plan.selection import Selection
from checks.plan.units import digest, package_inputs
from checks.plan.verdicts import NOT_STARTED
from checks.plan.verification import MissingPass, VerificationPlan
from checks.runtime import notes
from checks.runtime.git import git, repository
from checks.runtime.markup import decode_xml
from checks.runtime.package import Package, Run
from checks.runtime.process import logged, present
from checks.runtime.runner import UNFETCHED, UNPUSHED, UNREAD, Host, run
from tests.test_keys import NAMED, TSCONFIG
from tests.test_units import METADATA
lazy from checks.base.sides import Language
lazy from checks.plan.declaration import Context
lazy from checks.plan.tools import Tool

SELECTED = ("proto", "client", "home", "app")
NEXTEST = (
    '<testsuites name="nextest-run">'
    '<testsuite name="proto"><testcase name="tests::round_trip"/></testsuite>'
    '<testsuite name="client::wire"><testcase name="tests::encodes">'
    '<failure message="no"/></testcase></testsuite>'
    '<testsuite name="home"><testcase name="tests::waits">'
    '<error message="no"/></testcase></testsuite>'
    '<testsuite name="app"><testcase name="tests::flaky">'
    '<flakyFailure message="no"/></testcase></testsuite>'
    "</testsuites>"
)
PINS = FrozenOrderedDict({"PYTHON": "3.15.2", "NODE": "26.13.1"})
ABSENT = "no-such-program-of-checks"
PASS = Command(FrozenList(("pass",)))
FAIL = Command(FrozenList(("fail",)))
EDIT = Command(FrozenList(("edit", "app.py")))
SUITE = """\
[[suite]]
name = "scrub"
command = ["scrub", "--check", "--at=$NODE"]
tools = ["NODE"]
[[suite.when]]
tier = "commit"
"""


@dataclass(frozen=True, slots=True)
class FakeGate:
    declared: FrozenList[Unit]
    language: Language = "python"
    folders: FrozenList[str] = field(default_factory=FrozenList)
    inputs: str | None = ""
    chain: str = "toolchain"
    made: FrozenList[Callable[[Context], Unit]] = field(
        default_factory=FrozenList
    )

    @staticmethod
    def tools(_: str, /) -> FrozenList[Tool]:
        return FrozenList()

    @staticmethod
    def unready(_: str, _pins: Mapping[str, str], /) -> None:
        return None

    def toolchain(self, context: Context) -> str:
        return f"{self.chain} with {len(context.pins)} pins"

    def packages(self, context: Context) -> FrozenOrderedDict[str, str]:
        files = project(context.snapshot) if context.snapshot else ()
        return FrozenOrderedDict(
            (
                name,
                digest(
                    FrozenList(
                        f"{entry.blob} {entry.path}"
                        for entry in files
                        if entry.path.startswith(f"{name}/")
                    )
                ),
            )
            for name in self.folders
        )

    def generated(self, _: Context, /) -> str | None:
        return self.inputs

    def units(self, context: Context, /) -> FrozenList[Unit]:
        return self.declared + FrozenList(make(context) for make in self.made)


@dataclass(frozen=True, slots=True)
class Told:
    units: FrozenList[UnitResult]
    run: RunResult
    status: int
    stderr: str

    def of(self, name: str) -> FrozenList[UnitResult]:
        return FrozenList(told for told in self.units if told.unit == name)

    def statuses(self) -> FrozenList[tuple[str, str, str]]:
        return FrozenList(
            (told.unit, told.scope, told.status) for told in self.units
        )


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(text, encoding="utf-8")


def read(path: Path | str | None) -> str:
    return Path(path or "").read_text(encoding="utf-8")


def appended(path: Path, text: str) -> None:
    with path.open("a", encoding="utf-8") as output:
        _ = output.write(text)


def fake_runner(command: Command, log: str) -> int:
    program, *arguments = command.argv
    first, *_ = command.env.get("PATH", "").split(os.pathsep)
    extra = command.env.get("EXTRA", "")
    write(Path(log), f"{' '.join(command.argv)}\n{first}\n{extra}\n")
    appended(Path(log).parent / "calls", f"{program}\n")
    for path in arguments if program == "edit" else ():
        appended(Path(command.cwd, path), "# edited\n")
    return 1 if program == "fail" else 0


def installed(program: str, _: object) -> bool:
    return program != ABSENT


def host(tmp_path: Path, ceiling: int = 3600, **environment: str) -> Host:
    ticks = count()
    return Host(
        environment=FrozenOrderedDict({"PATH": "/usr/bin", **environment}),
        interpreter="/pinned/bin",
        clock=lambda: float(next(ticks)),
        present=installed,
        execute=fake_runner,
        write=partial(appended, tmp_path / "stdout"),
        tell=partial(appended, tmp_path / "stderr"),
        ceiling=ceiling,
    )


@pytest.fixture
def work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    empty = tmp_path / "gitconfig"
    write(empty, "")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.delenv("GIT_CONFIG_COUNT", raising=False)
    monkeypatch.setenv("STANDARDS_CACHE", str(tmp_path / "cache"))
    for folder in ("home", "project"):
        _ = pygit2.init_repository(str(tmp_path / folder))
    write(tmp_path / "home/tools.env", "PYTHON=3.15.2\n")
    write(tmp_path / "project/app.py", "VALUE = 1\n")
    write(tmp_path / "project/a/lib.py", "A = 1\n")
    write(tmp_path / "project/b/lib.py", "B = 1\n")
    (tmp_path / "logs").mkdir()
    return tmp_path


def packaged(gate: FakeGate) -> Package:
    return Package(gate.language, gate, gate, gate)


def started(
    work: Path, gate: FakeGate, selection: Selection | None = None
) -> Run:
    return Run(
        package=packaged(gate),
        selection=selection or Selection("commit"),
        project=str(work / "project"),
        home=str(work / "home"),
        pins=PINS,
        logs=str(work / "logs"),
    )


def gone(path: Path) -> str:
    text = read(path) if path.exists() else ""
    path.unlink(missing_ok=True)
    return text


def told(work: Path, status: int) -> Told:
    *units, last = gone(work / "stdout").splitlines()
    return Told(
        FrozenList(decode_json(line, UnitResult) for line in units),
        decode_json(last, RunResult),
        status,
        gone(work / "stderr"),
    )


def gated(
    work: Path,
    gate: FakeGate | Sequence[Unit],
    selection: Selection | None = None,
    ceiling: int = 3600,
    **environment: str,
) -> Told:
    given = gate if isinstance(gate, FakeGate) else FakeGate(FrozenList(gate))
    ran = host(work, ceiling, **environment)
    status = run(started(work, given, selection), ran)
    return told(work, status)


def calls(work: Path) -> FrozenList[str]:
    return FrozenList(gone(work / "logs/calls").splitlines())


def recorded(work: Path) -> FrozenOrderedDict[str, str]:
    repo = repository(str(work / "project"))
    assert repo is not None
    return FrozenOrderedDict(
        (key, repo.lookup_note(key, notes.REF).message.strip())
        for key in notes.lookup(repo) or ()
    )


def unit(check: str, command: Command = PASS) -> Unit:
    return Unit(check, "commit", "project", command)


def batch(check: str, step: Callable[..., Verdict], *packages: str) -> Unit:
    return Unit(
        check, "commit", "packages", step, packages=FrozenList(packages)
    )


def test_a_run_writes_a_result_for_each_unit_and_one_for_the_run(
    work: Path,
) -> None:
    found = gated(work, (unit("format"), unit("lint", FAIL)))
    (passing,) = found.of("format")
    (failing,) = found.of("lint")
    assert found.statuses() == (
        ("format", ".", "passed"),
        ("lint", ".", "failed"),
    )
    assert passing == UnitResult(
        language="python",
        kind="check",
        unit="format",
        scope=".",
        key=passing.key,
        status="passed",
        reason=None,
        fix=None,
        log=str(work / "logs/format.log"),
        seconds=1.0,
        findings=[],
    )
    assert failing.log == str(work / "logs/lint.log")
    assert failing.key != passing.key
    assert found.run == RunResult("commit", "failed", [], str(work / "logs"))
    assert found.status == 1
    assert not found.stderr
    assert recorded(work) == {passing.key: "python format ."}


def test_a_recorded_pass_is_not_run_again(work: Path) -> None:
    (first,) = gated(work, (unit("lint"),)).units
    assert calls(work) == ("pass",)
    again = gated(work, (unit("lint"),))
    assert again.units == (
        replace(first, status="recorded", log=None, seconds=None),
    )
    assert (again.status, again.run.status) == (0, "passed")
    assert not calls(work)
    forced = gated(work, (unit("lint"),), Selection("commit", lookup=False))
    assert forced.statuses() == (("lint", ".", "passed"),)
    assert calls(work) == ("pass",)


def test_a_command_runs_in_its_folder_with_its_environment(work: Path) -> None:
    command = Command(
        FrozenList(("pass", "--quiet")),
        FrozenOrderedDict({"EXTRA": "more", "LANG": "C"}),
        "a",
    )
    seen = FrozenList[Command]()

    def keeping(given: Command, log: str) -> int:
        nonlocal seen
        seen += (given,)
        return fake_runner(given, log)

    status = run(
        started(work, FakeGate(FrozenList((unit("lint", command),)))),
        replace(host(work, HOME="/home/me", LANG="sv"), execute=keeping),
    )
    assert status == 0
    (given,) = seen
    assert given.argv == ("pass", "--quiet")
    assert given.cwd == str(work / "project/a")
    assert given.env == {
        "PATH": "/usr/bin",
        "HOME": "/home/me",
        "LANG": "C",
        "EXTRA": "more",
    }
    assert read(work / "logs/lint.log") == "pass --quiet\n/usr/bin\nmore\n"


def test_a_file_changed_during_a_unit_leaves_its_scope_unrecorded(
    work: Path,
) -> None:
    found = gated(work, (unit("lint", EDIT), unit("format")))
    (lint,) = found.of("lint")
    (formatted,) = found.of("format")
    assert found.statuses() == (
        ("lint", ".", "passed"),
        ("format", ".", "passed"),
    )
    assert recorded(work) == {formatted.key: "python format ."}
    verified = gated(
        work,
        (unit("lint", EDIT), unit("format")),
        Selection("commit", "verify"),
    )
    assert verified.statuses() == (
        ("lint", ".", "unproven"),
        ("format", ".", "recorded"),
    )
    (unproven,) = verified.of("lint")
    assert unproven.key not in {lint.key, None}
    assert (verified.status, verified.run.status) == (1, "failed")
    assert calls(work) == ("edit", "pass")


def editing(context: Context, selected: FrozenList[str]) -> Verdict:
    assert selected == ("a", "b")
    appended(Path(context.project, "a/lib.py"), "# edited\n")
    appended(Path(context.logs, "lint.log"), "wrote the log\n")
    return Verdict("passed")


def test_a_file_changed_in_one_package_leaves_only_it_unrecorded(
    work: Path,
) -> None:
    gate = FakeGate(
        FrozenList((batch("lint", editing),)), folders=FrozenList(("a", "b"))
    )
    found = gated(work, gate)
    first, second = found.units
    assert found.statuses() == (
        ("lint", "a", "passed"),
        ("lint", "b", "passed"),
    )
    assert (first.log, first.seconds) == (second.log, second.seconds)
    assert read(first.log) == "wrote the log\n"
    assert recorded(work) == {second.key: "python lint b"}
    assert found.status == 0


def flaky(context: Context, selected: FrozenList[str]) -> Verdict:
    assert not selected
    assert context.snapshot is not None
    return Verdict("flaky")


def test_a_test_that_passed_on_its_retry_is_flaky_and_recorded(
    work: Path,
) -> None:
    tests = Unit("test", "commit", "project", flaky)
    found = gated(work, (tests,))
    (result,) = found.units
    assert result.status == "flaky"
    assert (result.log, result.seconds) == (str(work / "logs/test.log"), 1.0)
    assert (found.status, found.run.status) == (0, "passed")
    assert recorded(work) == {result.key: "python test ."}


def test_a_missing_tool_skips_the_unit_and_fails_it_in_ci(work: Path) -> None:
    lint = unit("lint", Command(FrozenList((ABSENT, "check"))))
    local = gated(work, (lint,))
    (skipped,) = local.units
    assert (skipped.status, skipped.reason, skipped.fix) == (
        "skipped",
        f"{ABSENT} not installed",
        f"install {ABSENT}",
    )
    assert (skipped.log, skipped.seconds) == (None, None)
    assert skipped.key is not None
    assert (local.status, local.run.status) == (0, "passed")
    in_ci = gated(work, (lint,), Selection("commit", strict=True))
    assert in_ci.units == (replace(skipped, status="failed"),)
    assert (in_ci.status, in_ci.run.status) == (1, "failed")
    assert not recorded(work)
    assert not calls(work)


def unable(*_: object) -> Verdict:
    return Verdict("skipped", "mutmut needs os.fork", "run it on Linux")


def nothing(*_: object) -> Verdict:
    return Verdict("skipped", "no sources")


def test_a_step_that_cannot_run_here_fails_in_ci_only_when_it_names_a_fix(
    work: Path,
) -> None:
    units = (
        Unit("mutation", "commit", "project", unable),
        Unit("unused", "commit", "project", nothing),
    )
    assert gated(work, units).statuses() == (
        ("mutation", ".", "skipped"),
        ("unused", ".", "skipped"),
    )
    in_ci = gated(work, units, Selection("commit", strict=True))
    assert in_ci.statuses() == (
        ("mutation", ".", "failed"),
        ("unused", ".", "skipped"),
    )
    assert FrozenList(told.log for told in in_ci.units) == (None, None)
    assert not recorded(work)


def nextest(_: Context, selected: FrozenList[str]) -> Verdict:
    credited = passed(
        "test",
        "1",
        Evidence(tests=decode_xml(NEXTEST)),
        selected,
        read_metadata(METADATA),
    )
    finding = Finding("test", "client::wire tests::encodes failed")
    return Verdict(
        "failed", "2 tests failed", "fix them", FrozenList((finding,)), credited
    )


def test_a_failed_batch_credits_the_packages_attribution_clears(
    work: Path,
) -> None:
    gate = FakeGate(
        FrozenList((batch("test", nextest),)), "rust", FrozenList(SELECTED)
    )
    found = gated(work, gate)
    assert found.statuses() == (
        ("test", "proto", "passed"),
        ("test", "client", "failed"),
        ("test", "home", "failed"),
        ("test", "app", "passed"),
    )
    proto, client, _, app = found.units
    assert not proto.findings
    assert (proto.reason, proto.fix) == (None, None)
    assert (client.reason, client.fix) == ("2 tests failed", "fix them")
    assert tuple(client.findings) == (
        Finding("test", "client::wire tests::encodes failed"),
    )
    assert recorded(work) == {
        proto.key: "rust test proto",
        app.key: "rust test app",
    }
    assert (found.status, found.run.status) == (1, "failed")
    again = gated(work, gate, Selection("commit", "verify"))
    assert again.statuses() == (
        ("test", "proto", "recorded"),
        ("test", "client", "unproven"),
        ("test", "home", "unproven"),
        ("test", "app", "recorded"),
    )


def unselected(_: Context, selected: FrozenList[str]) -> Verdict:
    return Verdict("failed" if selected else "passed")


def test_a_package_check_runs_over_the_packages_without_a_pass(
    work: Path,
) -> None:
    folders = FrozenList(("a", "b"))
    one = FakeGate(FrozenList((batch("lint", flaky, "a"),)), folders=folders)
    both = FakeGate(FrozenList((batch("lint", unselected),)), folders=folders)
    with pytest.raises(AssertionError):
        _ = gated(work, one)
    assert gated(work, both).statuses() == (
        ("lint", "a", "failed"),
        ("lint", "b", "failed"),
    )
    none = FakeGate(FrozenList((batch("core", unselected),)))
    found = gated(work, none)
    (result,) = found.units
    assert (result.scope, result.key, result.status) == (".", None, "passed")
    assert not recorded(work)


def remaining(_: Context, selected: FrozenList[str]) -> Verdict:
    rest = FrozenList(selected[1:])
    return Verdict("failed", passed=rest) if rest else Verdict("passed")


def test_a_package_with_a_recorded_pass_is_left_out_of_the_next_run(
    work: Path,
) -> None:
    folders = FrozenList(("a", "b"))
    failing = FakeGate(FrozenList((batch("lint", remaining),)), folders=folders)
    assert gated(work, failing).statuses() == (
        ("lint", "a", "failed"),
        ("lint", "b", "passed"),
    )
    again = gated(work, failing)
    assert again.statuses() == (
        ("lint", "b", "recorded"),
        ("lint", "a", "passed"),
    )
    recorded_b, ran_a = again.units
    assert (recorded_b.log, ran_a.log) == (None, str(work / "logs/lint.log"))
    assert FrozenList(sorted(recorded(work).values())) == (
        "python lint a",
        "python lint b",
    )


def test_a_declared_verdict_is_reported_and_nothing_runs(work: Path) -> None:
    types = Unit("types", "commit", "project", Verdict("skipped", "no uv.lock"))
    found = gated(work, (types,))
    (result,) = found.units
    assert (result.status, result.reason, result.key) == (
        "skipped",
        "no uv.lock",
        None,
    )
    assert found.status == 0
    assert not (work / "logs/types.log").exists()


def test_only_the_chosen_units_of_the_tier_run(work: Path) -> None:
    units = (
        unit("format"),
        unit("lint"),
        Unit("mutation", "release", "project", FAIL),
    )
    found = gated(
        work, units, Selection("commit", checks=FrozenList(("lint",)))
    )
    assert found.statuses() == (("lint", ".", "passed"),)


def test_an_unknown_check_ends_the_run_as_an_error_before_any_unit(
    work: Path,
) -> None:
    found = gated(
        work, (unit("lint"),), Selection("commit", checks=FrozenList(("typo",)))
    )
    assert not found.units
    assert (found.status, found.run.status) == (2, "error")
    (error,) = found.run.errors
    assert "--checks names typo" in error
    assert_lines_name_the_fix(found.run.errors)
    assert not calls(work)


def test_generated_inputs_that_cannot_be_fingerprinted_are_an_error(
    work: Path,
) -> None:
    found = gated(work, FakeGate(FrozenList((unit("lint"),)), inputs=None))
    assert not found.units
    assert (found.status, found.run.status) == (2, "error")
    assert_lines_name_the_fix(found.run.errors)


def breaking(context: Context) -> str | None:
    return None if Path(context.project, "broken").exists() else "1"


def test_a_fingerprint_lost_during_the_run_ends_it_as_an_error(
    work: Path,
) -> None:
    lint = Unit(
        "lint",
        "commit",
        "project",
        Command(FrozenList(("edit", "broken"))),
        version=breaking,
    )
    found = gated(work, (lint, unit("format")))
    assert found.statuses() == (
        ("lint", ".", "passed"),
        ("format", ".", "passed"),
    )
    lint_result, format_result = found.units
    assert lint_result.key is not None
    assert format_result.key is None
    assert (found.status, found.run.status) == (2, "error")
    (error,) = found.run.errors
    assert "lint" in error
    assert not recorded(work)


def test_a_unit_the_run_leaves_out_is_not_keyed(work: Path) -> None:
    write(work / "project/broken", "")
    mutation = Unit("mutation", "release", "project", FAIL, version=breaking)
    unpicked = Unit("types", "commit", "project", FAIL, version=breaking)
    found = gated(
        work,
        (unit("lint"), mutation, unpicked),
        Selection("commit", checks=FrozenList(("lint",))),
    )
    assert found.statuses() == (("lint", ".", "passed"),)
    assert (found.status, found.run.errors) == (0, [])
    assert len(recorded(work)) == 1


def test_a_file_an_exception_names_is_read_by_both_sides(work: Path) -> None:
    write(work / "project/exceptions.toml", NAMED)
    write(work / "project/tests/test_core.py", "helper = 1\n")
    write(work / "project/tests/test_other.py", "other = 1\n")
    unused = Unit("unused", "commit", "project", PASS, side="sources")
    verify = Selection("commit", "verify")
    assert gated(work, (unused,)).statuses() == (("unused", ".", "passed"),)
    write(work / "project/tests/test_other.py", "other = 2\n")
    assert gated(work, (unused,), verify).statuses() == (
        ("unused", ".", "recorded"),
    )
    write(work / "project/tests/test_core.py", "helper = 2\n")
    assert gated(work, (unused,), verify).statuses() == (
        ("unused", ".", "unproven"),
    )


def test_a_suite_is_keyed_and_recorded_at_the_tier_that_runs_it(
    work: Path,
) -> None:
    write(work / "project/checks.toml", SUITE.replace("commit", "step"))
    assert not gated(work, ()).units
    found = gated(work, (), Selection("step"))
    (scrub,) = found.units
    assert scrub.status == "passed"
    assert recorded(work) == {scrub.key: "python suite scrub"}
    assert gated(work, (), Selection("step")).statuses() == (
        ("scrub", "scrub", "recorded"),
    )


def test_out_of_git_every_unit_runs_and_none_is_keyed(tmp_path: Path) -> None:
    for folder in ("home", "project", "logs"):
        (tmp_path / folder).mkdir()
    found = gated(tmp_path, (unit("lint"),))
    (result,) = found.units
    assert (result.status, result.key) == ("passed", None)
    assert found.status == 0
    verified = gated(tmp_path, (unit("lint"),), Selection("commit", "verify"))
    assert verified.statuses() == (("lint", ".", "unproven"),)


def test_a_project_whose_standards_are_out_of_git_is_not_keyed(
    work: Path,
) -> None:
    (work / "plain").mkdir()
    gate = FakeGate(FrozenList((unit("lint"),)))
    plain = replace(started(work, gate), home=str(work / "plain"))
    assert run(plain, host(work)) == 0
    (result,) = told(work, 0).units
    assert result.key is None
    assert not recorded(work)


def key_of(work: Path, language: Language) -> str | None:
    gate = FakeGate(FrozenList((unit("lint"),)), language=language)
    (result,) = gated(work, gate).units
    return result.key


def test_a_key_holds_the_core_and_its_own_package_only(work: Path) -> None:
    for folder in ("checks", *(f"packages/{name}" for name in LANGUAGES)):
        write(work / f"home/{folder}/src/part.py", "PART = 1\n")
    python, rust = key_of(work, "python"), key_of(work, "rust")
    assert python is not None
    assert rust is not None
    write(work / "home/packages/typescript/config/lint.toml", "edited = 1\n")
    write(work / "home/README.md", "edited\n")
    assert (key_of(work, "python"), key_of(work, "rust")) == (python, rust)
    write(work / "home/packages/rust/src/part.py", "PART = 2\n")
    assert key_of(work, "python") == python
    edited = key_of(work, "rust")
    assert edited != rust
    write(work / "home/checks/src/part.py", "PART = 2\n")
    assert key_of(work, "python") != python
    assert key_of(work, "rust") != edited


def test_a_suite_runs_its_arguments_with_the_pins_and_the_pinned_python_first(
    work: Path,
) -> None:
    write(work / "project/checks.toml", SUITE)
    seen = FrozenList[Command]()

    def keeping(given: Command, log: str) -> int:
        nonlocal seen
        seen += (given,)
        return fake_runner(given, log)

    gate = FakeGate(FrozenList((unit("lint"),)))
    given = replace(host(work, NODE="0.0.1", LANG="sv"), execute=keeping)
    assert run(started(work, gate), given) == 0
    lint, scrub = told(work, 0).units
    assert (scrub.kind, scrub.unit, scrub.scope, scrub.status) == (
        "suite",
        "scrub",
        "scrub",
        "passed",
    )
    assert scrub.log == str(work / "logs/scrub.log")
    assert read(scrub.log) == "scrub --check --at=26.13.1\n/pinned/bin\n\n"
    _, suite = seen
    assert suite.cwd == str(work / "project")
    assert suite.env == {
        "PATH": f"/pinned/bin{os.pathsep}/usr/bin",
        "NODE": "26.13.1",
        "LANG": "sv",
        "PYTHON": "3.15.2",
    }
    assert recorded(work) == {
        lint.key: "python lint .",
        scrub.key: "python suite scrub",
    }
    again = gated(work, (unit("lint"),))
    assert again.statuses() == (
        ("lint", ".", "recorded"),
        ("scrub", "scrub", "recorded"),
    )
    assert calls(work) == ("pass", "scrub")


def test_a_suite_whose_program_is_missing_is_skipped(work: Path) -> None:
    write(work / "project/checks.toml", SUITE.replace('"scrub"', f'"{ABSENT}"'))
    found = gated(work, ())
    (scrub,) = found.units
    assert (scrub.status, scrub.reason, scrub.fix) == (
        "skipped",
        f"{ABSENT} not installed",
        f"install {ABSENT}",
    )
    assert not calls(work)


def test_a_program_is_looked_for_on_its_path_or_in_its_folder(
    work: Path,
) -> None:
    write(
        work / "project/checks.toml",
        SUITE
        + SUITE.replace('name = "scrub"', 'name = "local"').replace(
            '["scrub"', '["tools/scrub"'
        ),
    )
    asked = FrozenList[tuple[str, str]]()

    def asking(program: str, environment: FrozenOrderedDict[str, str]) -> bool:
        nonlocal asked
        asked += ((program, environment.get("PATH", "")),)
        return True

    local = Command(FrozenList(("bin/pass",)), cwd="a")
    gate = FakeGate(FrozenList((unit("lint", local),)))
    assert run(started(work, gate), replace(host(work), present=asking)) == 0
    assert told(work, 0).statuses() == (
        ("lint", ".", "passed"),
        ("scrub", "scrub", "passed"),
        ("local", "local", "passed"),
    )
    suite_path = f"/pinned/bin{os.pathsep}/usr/bin"
    assert asked == (
        (str(work / "project/a/bin/pass"), "/usr/bin"),
        ("scrub", suite_path),
        (str(work / "project/tools/scrub"), suite_path),
    )


def test_a_suite_runs_on_the_plain_path_without_a_pinned_python(
    work: Path,
) -> None:
    write(work / "project/checks.toml", SUITE)
    gate = FakeGate(FrozenList())
    status = run(started(work, gate), replace(host(work), interpreter=None))
    assert status == 0
    assert read(work / "logs/scrub.log").splitlines() == [
        "scrub --check --at=26.13.1",
        "/usr/bin",
        "",
    ]


def sourced(*, proven: bool) -> FakeGate:
    def answer(_: Context) -> bool:
        return proven

    api = Unit(
        "api",
        "commit",
        "project",
        PASS,
        sources=Sources("linux", bool, answer, candidate_inputs),
    )
    return FakeGate(FrozenList((api,)), "typescript")


def test_a_pass_is_also_recorded_under_the_sources_key_when_proven(
    work: Path,
) -> None:
    write(work / "project/tsconfig.json", TSCONFIG)
    write(work / "project/app.ts", "export const value = 1;\n")
    (work / "project/app.py").unlink()
    for folder in ("a", "b"):
        (work / "project" / folder / "lib.py").unlink()
    (unproven,) = gated(work, sourced(proven=False)).units
    assert recorded(work) == {unproven.key: "typescript api ."}
    write(work / "project/app.spec.ts", "test();\n")
    (result,) = gated(work, sourced(proven=True)).units
    assert result.key != unproven.key
    assert FrozenList(sorted(recorded(work).values())) == (
        "typescript api .",
        "typescript api .",
        "typescript api @sources",
    )
    write(work / "project/app.spec.ts", "test(); test();\n")
    again = gated(work, sourced(proven=True))
    assert again.statuses() == (("api", ".", "recorded"),)
    assert not calls(work)[2:]


def test_recorded_passes_are_pushed_to_origin_at_the_end(work: Path) -> None:
    _ = pygit2.init_repository(str(work / "origin.git"), bare=True)
    repo = repository(str(work / "project"))
    assert repo is not None
    _ = repo.remotes.create("origin", str(work / "origin.git"))
    found = gated(work, (unit("lint"),))
    assert not found.stderr
    origin = repository(str(work / "origin.git"))
    assert origin is not None
    assert notes.lookup(origin) == tuple(recorded(work))
    clone = work / "clone"
    _ = pygit2.init_repository(str(clone))
    write(clone / "app.py", "VALUE = 1\n")
    write(clone / "a/lib.py", "A = 1\n")
    write(clone / "b/lib.py", "B = 1\n")
    cloned = repository(str(clone))
    assert cloned is not None
    _ = cloned.remotes.create("origin", str(work / "origin.git"))
    gate = FakeGate(FrozenList((unit("lint"),)))
    there = replace(started(work, gate), project=str(clone))
    assert run(there, host(work)) == 0
    assert told(work, 0).statuses() == (("lint", ".", "recorded"),)


def test_passes_that_cannot_be_pushed_are_told_and_do_not_fail_the_run(
    work: Path,
) -> None:
    repo = repository(str(work / "project"))
    assert repo is not None
    _ = repo.remotes.create("origin", str(work / "missing.git"))
    found = gated(work, (unit("lint"),))
    assert found.status == 0
    assert found.stderr.startswith("git fetch failed: ")
    assert f"\n{UNPUSHED}: git push failed: " in found.stderr
    assert len(recorded(work)) == 1
    quiet = gated(work, (unit("lint"),))
    assert quiet.stderr.startswith("git fetch failed: ")
    assert UNPUSHED not in quiet.stderr


def test_a_logged_command_writes_both_streams_to_its_log(
    tmp_path: Path,
) -> None:
    script = "import os, sys; print(os.getcwd()); sys.stderr.write(os.environ['A']); sys.exit(3)"
    log = tmp_path / "run.log"
    command = Command(
        FrozenList((sys.executable, "-c", script)),
        FrozenOrderedDict({"A": "given"}),
        str(tmp_path),
    )
    assert logged(command, str(log)) == 3
    assert read(log) == f"{tmp_path}\ngiven"
    missing = replace(command, argv=FrozenList((ABSENT,)))
    assert logged(missing, str(log)) == NOT_STARTED
    assert ABSENT in read(log)


def test_a_program_is_looked_for_along_the_path_it_would_run_with(
    tmp_path: Path,
) -> None:
    here = FrozenOrderedDict({"PATH": str(Path(sys.executable).parent)})
    elsewhere = FrozenOrderedDict({"PATH": str(tmp_path)})
    name = Path(sys.executable).name
    assert present(name, here)
    assert not present(name, elsewhere)
    assert present(sys.executable, FrozenOrderedDict())
    assert not present(ABSENT, here)


PLAN = Selection("commit", "verify-plan")
AFFECTED = Selection("commit", "affected")
ERROR = '{"status": "error", "missing": [], "checks": [], "suites": []}\n'


@dataclass(frozen=True, slots=True)
class Dry:
    status: int
    stdout: str
    stderr: str

    def plan(self) -> VerificationPlan:
        (line,) = self.stdout.splitlines()
        return decode_json(line, VerificationPlan)


def dry(
    work: Path, gate: FakeGate | Sequence[Unit], selection: Selection
) -> Dry:
    given = gate if isinstance(gate, FakeGate) else FakeGate(FrozenList(gate))
    status = run(started(work, given, selection), host(work))
    return Dry(status, gone(work / "stdout"), gone(work / "stderr"))


def workspace() -> FakeGate:
    return FakeGate(
        FrozenList((
            unit("format"),
            batch("lint", remaining),
            Unit("types", "commit", "project", Verdict("skipped", "no lock")),
            unit("test", FAIL),
        )),
        folders=FrozenList(("a", "b")),
    )


def test_a_verification_plan_names_what_has_no_recorded_pass(
    work: Path,
) -> None:
    write(work / "project/checks.toml", SUITE)
    gate = workspace()
    first = dry(work, gate, PLAN)
    assert first.status == 1
    assert not first.stderr
    assert not calls(work)
    assert not recorded(work)
    plan = first.plan()
    assert first.stdout.startswith('{"status": "missing", "missing": [{"scope"')
    assert FrozenList(
        (missing.unit, missing.scope) for missing in plan.missing
    ) == (
        ("format", "."),
        ("lint", "a"),
        ("lint", "b"),
        ("test", "."),
        ("scrub", "scrub"),
    )
    assert (plan.checks, plan.suites) == (["format", "lint", "test"], ["scrub"])
    ran = gated(work, gate)
    keys = FrozenOrderedDict(
        ((told.unit, told.scope), told.key or "") for told in ran.units
    )
    assert FrozenList(plan.missing) == FrozenList(
        MissingPass(scope, name, key)
        for (name, scope), key in keys.items()
        if name != "types"
    )
    again = dry(work, gate, PLAN)
    assert again.status == 1
    assert again.plan() == VerificationPlan(
        "missing",
        [
            MissingPass("a", "lint", required(keys, ("lint", "a"))),
            MissingPass(".", "test", required(keys, ("test", "."))),
        ],
        ["lint", "test"],
        [],
    )
    picked = replace(PLAN, checks=FrozenList(("format",)))
    proven = dry(work, gate, picked)
    assert (proven.status, proven.stderr) == (0, "")
    assert proven.stdout == (
        '{"status": "proven", "missing": [], "checks": [], "suites": []}\n'
    )


def test_a_plan_that_cannot_be_made_is_an_error_told_on_stderr(
    work: Path,
) -> None:
    unknown = replace(PLAN, checks=FrozenList(("lnt",)))
    found = dry(work, (unit("lint"),), unknown)
    assert (found.status, found.stdout) == (2, ERROR)
    assert found.stderr.startswith("--checks names lnt, which is no check")
    assert_lines_name_the_fix(found.stderr.splitlines())
    unprintable = FakeGate(FrozenList((unit("lint"),)), inputs=None)
    lost = dry(work, unprintable, PLAN)
    assert (lost.status, lost.stdout) == (2, ERROR)
    assert_lines_name_the_fix(lost.stderr.splitlines())
    failed = Unit("core", "commit", "project", Verdict("failed", "no metadata"))
    declared = dry(work, (failed,), PLAN)
    assert (declared.status, declared.stdout) == (2, ERROR)
    assert declared.stderr.startswith("core failed without running")
    assert not calls(work)


def test_a_plan_needs_recorded_passes_it_can_fetch_and_read(
    work: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    assert_lines_name_the_fix((UNFETCHED, UNREAD))
    plain = tmp_path_factory.mktemp("plain")
    for folder in ("home", "project", "logs"):
        (plain / folder).mkdir()
    outside = dry(plain, (), PLAN)
    assert outside == Dry(2, ERROR, f"{UNREAD}\n")
    assert dry(plain, (), AFFECTED) == Dry(0, "", "")
    repo = repository(str(work / "project"))
    assert repo is not None
    blob = repo.create_blob(b"no notes")
    _ = repo.references.create(notes.REF, blob)
    unreadable = dry(work, (), PLAN)
    assert unreadable == Dry(2, ERROR, f"{UNREAD}\n")
    verified = gated(work, (unit("lint"),), Selection("commit", "verify"))
    assert (verified.status, verified.run.errors) == (1, [])
    repo.references.delete(notes.REF)
    _ = repo.remotes.create("origin", str(work / "missing.git"))
    unfetched = dry(work, (), PLAN)
    assert (unfetched.status, unfetched.stdout) == (2, ERROR)
    assert unfetched.stderr.startswith("git fetch failed: ")
    assert unfetched.stderr.endswith(f"\n{UNFETCHED}\n")
    _ = pygit2.init_repository(str(work / "missing.git"), bare=True)
    assert dry(work, (), PLAN) == Dry(
        0,
        '{"status": "proven", "missing": [], "checks": [], "suites": []}\n',
        "",
    )


def test_affected_lists_the_packages_and_suites_a_run_would_check(
    work: Path,
) -> None:
    write(work / "project/checks.toml", SUITE)
    gate = workspace()
    first = dry(work, gate, AFFECTED)
    assert first == Dry(0, "a\nb\nscrub\n", "")
    assert not calls(work)
    assert not recorded(work)
    _ = gated(work, gate)
    assert dry(work, gate, AFFECTED) == Dry(0, "a\n", "")
    write(work / "project/b/lib.py", "B = 2\n")
    assert dry(work, gate, AFFECTED) == Dry(0, "a\nb\nscrub\n", "")
    unknown = replace(AFFECTED, suite="scrb")
    refused = dry(work, gate, unknown)
    assert (refused.status, refused.stdout) == (2, "")
    assert refused.stderr.startswith("--suite names scrb, which is no suite")


def test_verifying_an_unknown_check_ends_the_run_as_an_error(
    work: Path,
) -> None:
    unknown = Selection("commit", "verify", checks=FrozenList(("lnt",)))
    found = gated(work, (unit("lint"),), unknown)
    assert not found.units
    assert (found.status, found.run.status) == (2, "error")
    assert_lines_name_the_fix(found.run.errors)


def absent(_program: str, _environment: Mapping[str, str]) -> bool:
    return False


def test_a_recorded_pass_needs_no_program_to_prove_it(work: Path) -> None:
    lint = FakeGate(FrozenList((unit("lint"),)))
    assert gated(work, lint).statuses() == (("lint", ".", "passed"),)
    assert calls(work) == ("pass",)
    bare = replace(host(work), present=absent)
    in_ci = Selection("commit", strict=True)
    status = run(started(work, lint, in_ci), bare)
    assert told(work, status).statuses() == (("lint", ".", "recorded"),)
    assert status == 0
    assert not calls(work)


def test_a_newly_ignored_file_leaves_the_key(work: Path) -> None:
    generated = work / "project/target/generated"
    write(generated, "first build")
    lint = (unit("lint"),)
    assert gated(work, lint).statuses() == (("lint", ".", "passed"),)
    write(work / "project/.gitignore", "target/\n")
    assert gated(work, lint).statuses() == (("lint", ".", "passed"),)
    write(generated, "next build")
    assert gated(work, lint).statuses() == (("lint", ".", "recorded"),)


def mode_run(
    work: Path, project: Path, selection: Selection | None = None
) -> Told:
    gate = FakeGate(FrozenList(), made=FrozenList((mode,)))
    given = replace(started(work, gate, selection), project=str(project))
    return told(work, run(given, host(work)))


def mode_log(found: Told) -> str:
    (result,) = found.of("mode")
    return read(result.log)


def test_a_staged_script_mode_change_invalidates_the_mode_pass(
    work: Path,
) -> None:
    project = work / "project"
    script = project / "launch now"
    write(script, "#!/usr/bin/env python3\n")
    script.chmod(0o755)
    write(project / "example.txt", "A shell script begins with\n#!/bin/sh\n")
    _ = git(str(project), "add", "--", "launch now", "example.txt")
    write(project / "untracked", "#!/usr/bin/env python3\n")
    verify = Selection("commit", "verify")
    assert mode_run(work, project).statuses() == (("mode", ".", "passed"),)
    assert mode_run(work, project, verify).status == 0
    _ = git(str(project), "update-index", "--chmod=-x", "launch now")
    assert mode_run(work, project, verify).status == 1
    write(script, "Unstaged work\n")
    failed = mode_run(work, project)
    assert failed.status == 1
    assert "git update-index --chmod=+x -- 'launch now'" in mode_log(failed)
    write(project / "exceptions.toml", entry("launch now", "mode"))
    assert mode_run(work, project).status == 0
    (project / "exceptions.toml").unlink()
    write(script, "#!/usr/bin/env python3\n")
    _ = git(str(project), "update-index", "--chmod=+x", "--", "launch now")
    assert mode_run(work, project).status == 0


def test_a_nested_project_catches_a_mode_dropped_at_the_root(
    work: Path,
) -> None:
    root = work / "project"
    script = root / "tools/run"
    write(script, "#!/usr/bin/env python3\n")
    write(root / "package/README.md", "# Package\n")
    _ = git(str(root), "config", "core.fileMode", "true")
    script.chmod(0o755)
    _ = git(str(root), "add", "--", "tools/run", "package/README.md")
    nested = root / "package"
    verify = Selection("commit", "verify")
    assert mode_run(work, nested).status == 0
    script.chmod(0o644)
    assert mode_run(work, nested, verify).status == 1
    failed = mode_run(work, nested)
    assert failed.status == 1
    assert "chmod +x -- tools/run" in mode_log(failed)
    script.chmod(0o755)
    assert mode_run(work, nested).status == 0
    _ = git(str(root), "config", "core.fileMode", "false")
    script.chmod(0o644)
    assert mode_run(work, nested).status == 0
    _ = git(str(root), "update-index", "--chmod=-x", "--", "tools/run")
    assert mode_run(work, nested).status == 1


def test_step_tells_its_plan_before_its_first_unit(work: Path) -> None:
    units = (unit("format"), unit("lint", FAIL))
    first = gated(work, units, Selection("step"))
    assert first.stderr == (
        "plan: format run; no recorded duration; budget 1h 00m\n"
        "plan: lint run; no recorded duration; budget 1h 00m\n"
        "plan: step runs 2 units, none with a recorded duration\n"
    )
    second = gated(work, units, Selection("step"))
    assert second.stderr == (
        "plan: format . recorded\n"
        "plan: lint run; no recorded duration; budget 1h 00m\n"
        "plan: step runs 1 unit, none with a recorded duration\n"
    )
    forced = gated(work, units, Selection("step", lookup=False))
    first_line, *_ = forced.stderr.splitlines()
    assert first_line == "plan: format run; last took 1s; budget 10m 00s"
    assert not gated(work, units).stderr


def test_the_plan_mode_prints_the_plan_and_runs_nothing(work: Path) -> None:
    units = (unit("format"), unit("lint"))
    _ = gated(work, (unit("format"),))
    _ = calls(work)
    planned = run(
        started(
            work, FakeGate(FrozenList(units)), Selection("release", "plan")
        ),
        host(work),
    )
    assert planned == 0
    assert gone(work / "stdout") == (
        "plan: format . recorded\n"
        "plan: lint run; no recorded duration; budget 1h 00m\n"
        "plan: release runs 1 unit, none with a recorded duration\n"
    )
    assert not calls(work)


def sleeping(context: Context, _: FrozenList[str]) -> Verdict:
    argv = FrozenList((sys.executable, "-c", "import time; time.sleep(30)"))
    done = logged(Command(argv), str(Path(context.logs, "slow.log")))
    return Verdict("passed" if done == 0 else "failed")


def test_a_unit_past_its_budget_fails_with_its_time_and_log(work: Path) -> None:
    slow = Unit("slow", "commit", "project", sleeping)
    found = gated(work, (slow,), ceiling=1)
    (result,) = found.of("slow")
    assert result.status == "failed"
    log = str(work / "logs/slow.log")
    assert result.reason is not None
    assert result.reason.startswith("over budget: ")
    assert result.reason.endswith(f"s of 1s; log: {log}")
    assert not recorded(work)


def test_a_failed_command_without_a_reason_names_its_last_line(
    work: Path,
) -> None:
    (failing,) = gated(work, (unit("lint", FAIL),)).units
    assert failing.reason == "/usr/bin"


@dataclass(frozen=True, slots=True)
class FixtureLanguage:
    edges: FrozenOrderedDict[str, FrozenList[str]]

    @staticmethod
    def tools(_: str, /) -> FrozenList[Tool]:
        return FrozenList()

    @staticmethod
    def unready(_: str, _pins: Mapping[str, str], /) -> None:
        return None

    @staticmethod
    def toolchain(_: Context, /) -> str:
        return "fixture 1.0"

    def packages(self, context: Context, /) -> FrozenOrderedDict[str, str]:
        listed = FrozenList(
            File(entry.path, f"{entry.mode} {entry.blob}")
            for entry in (project(context.snapshot) if context.snapshot else ())
        )
        owners = FrozenOrderedDict(
            (file.path, folder)
            for file in listed
            for folder, _, _ in (file.path.partition("/"),)
            if folder in self.edges
        )
        return package_inputs(listed, owners, self.edges, ())

    @staticmethod
    def generated(_: Context, /) -> str | None:
        return ""

    @staticmethod
    def units(_: Context, /) -> FrozenList[Unit]:
        return FrozenList((batch("lint", linted),))


def linted(_: Context, selected: FrozenList[str]) -> Verdict:
    return Verdict("passed" if selected else "failed")


def fixture_run(work: Path, selection: Selection) -> int:
    language = FixtureLanguage(
        FrozenOrderedDict({"lib": FrozenList(), "app": FrozenList(("lib",))})
    )
    found = Package("fixture", language, language, language)
    return run(
        Run(
            package=found,
            selection=selection,
            project=str(work / "project"),
            home=str(work / "home"),
            pins=PINS,
            logs=str(work / "logs"),
        ),
        host(work),
    )


def fixture_dry(work: Path, selection: Selection) -> Dry:
    status = fixture_run(work, selection)
    return Dry(status, gone(work / "stdout"), gone(work / "stderr"))


def test_the_core_plans_keys_records_and_verifies_a_fixture_language(
    work: Path,
) -> None:
    write(work / "project/lib/core.fx", "lib\n")
    write(work / "project/app/main.fx", "app\n")
    assert fixture_dry(work, AFFECTED) == Dry(0, "lib\napp\n", "")
    ran = told(work, fixture_run(work, Selection("commit")))
    assert ran.statuses() == (
        ("lint", "lib", "passed"),
        ("lint", "app", "passed"),
    )
    assert FrozenOrderedSet(result.language for result in ran.units) == (
        FrozenOrderedSet(("fixture",))
    )
    assert FrozenList(sorted(recorded(work).values())) == (
        "fixture lint app",
        "fixture lint lib",
    )
    verified = told(work, fixture_run(work, Selection("commit", "verify")))
    assert verified.status == 0
    assert verified.statuses() == (
        ("lint", "lib", "recorded"),
        ("lint", "app", "recorded"),
    )
    assert fixture_dry(work, PLAN).plan().status == "proven"
    assert fixture_dry(work, AFFECTED) == Dry(0, "", "")
    write(work / "project/app/main.fx", "app 2\n")
    assert fixture_dry(work, AFFECTED) == Dry(0, "app\n", "")
    write(work / "project/app/main.fx", "app\n")
    write(work / "project/lib/core.fx", "lib 2\n")
    assert fixture_dry(work, AFFECTED) == Dry(0, "lib\napp\n", "")
    unproven = told(work, fixture_run(work, Selection("commit", "verify")))
    assert unproven.status == 1
    assert unproven.statuses() == (
        ("lint", "lib", "unproven"),
        ("lint", "app", "unproven"),
    )
