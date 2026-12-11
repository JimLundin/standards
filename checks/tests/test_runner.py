from dataclasses import replace
from os import pathsep
from pathlib import Path, PurePosixPath
from shutil import copytree
from sys import executable
from typing import Final, final
lazy from collections.abc import Mapping, Sequence

import pygit2
import pytest
from standards_testkit.fakes import ABSENT, PASS, Spy, Told, check
from standards_testkit.fixes import assert_lines_name_the_fix
from standards_testkit.helpers import GIT, PINS, entry, ok
from standards_testkit.runner import (
    FakeLanguage,
    appended,
    batch,
    calls,
    checkout,
    fake_tools,
    host,
    read,
    recorded,
    run_fake,
    started,
    synced_run,
    told,
    write,
)
from std.collections import FrozenList, FrozenOrderedDict, FrozenOrderedSet
from std.record import record
from std.result import Ok, Result
from std.schema import Malformed

from checks.base.git_index import File, GitFailure, project_entries
from checks.base.sides import Files
from checks.base.values import Failed, Flaky, Passed, Reason, Skipped, Verdict
from checks.languages.shared import repository_checks
from checks.plan.declaration import (
    Check,
    Command,
    Finished,
    Invocation,
    Tools,
    UnreadableError,
)
from checks.plan.digests import package_inputs
from checks.plan.results import Logged
from checks.plan.selection import Selection
from checks.plan.verdicts import NOT_STARTED
from checks.runtime import notes, pool
from checks.runtime.git import git, repository
from checks.runtime.package import Package, Run
from checks.runtime.process import SUBPROCESSES, logged
from checks.runtime.runner import UNFETCHED, UNREAD, UNSTORED, run, unkept
from checks.runtime.stream import CheckLine, RunResult
from tests.test_keys import NAMED
lazy from checks.base.sides import Language
lazy from checks.plan.declaration import Context
lazy from checks.plan.tools import Tool

FAIL: Final = Command(argv=FrozenList(("fail",)))
EDIT: Final = Command(argv=FrozenList(("edit", "app.py")))
COMMAND_CHECK: Final = """\
[[check]]
name = "scrub"
command = ["scrub", "--check", "--at=$NODE"]
tools = ["NODE"]
"""


@pytest.fixture
def work(tmp_path: Path) -> Path:
    return checkout(tmp_path)


def watched(work: Path) -> tuple[Tools, Spy[Invocation]]:
    tools = fake_tools(work / "logs")
    seen: Spy[Invocation] = Spy()

    def keeping(given: Invocation) -> Finished:
        seen.record(given)
        return tools.run(given)

    return Tools(run=keeping, locate=tools.locate), seen


def test_a_run_writes_a_result_for_each_check_and_one_for_the_run(
    work: Path,
) -> None:
    found = run_fake(work, fake=(check("format"), check("lint", command=FAIL)))
    (passing,) = found.of("format")
    (failing,) = found.of("lint")
    assert found.statuses() == (
        ("format", PurePosixPath("."), "passed"),
        ("lint", PurePosixPath("."), "failed"),
    )
    assert passing == CheckLine(
        language="python",
        kind="check",
        check="format",
        scope=".",
        key=passing.key,
        status="passed",
        reason=None,
        logged=Logged(log=str(work / "logs/format.log"), seconds=1.0),
        findings=[],
    )
    assert failing.logged is not None
    assert failing.logged.log == str(work / "logs/lint.log")
    assert failing.key != passing.key
    assert found.run == RunResult(
        status="failed", errors=[], logs=str(work / "logs")
    )
    assert found.status == 1
    assert not found.stderr
    assert recorded(work) == FrozenOrderedDict({passing.key: "python format ."})


def test_a_recorded_pass_is_not_run_again(work: Path) -> None:
    (first,) = run_fake(work, fake=(check("lint"),)).checks
    assert calls(work) == ("pass",)
    again = run_fake(work, fake=(check("lint"),))
    assert again.checks == (replace(first, status="recorded", logged=None),)
    assert (again.status, again.run.status) == (0, "passed")
    assert not calls(work)


def test_a_command_runs_in_its_folder_with_its_environment(work: Path) -> None:
    command = Command(
        argv=FrozenList(("pass", "--quiet")),
        env=FrozenOrderedDict({"EXTRA": "more", "LANG": "C"}),
        cwd="a",
    )
    fake = FakeLanguage(declared=FrozenList((check("lint", command=command),)))
    begun = started(
        work,
        fake=fake,
        environment=FrozenOrderedDict({"HOME": "/home/me", "LANG": "sv"}),
    )
    tools, seen = watched(work)
    status = run(replace(begun, tools=tools), host=host(work))
    assert status == 0
    (given,) = seen.seen()
    assert given.argv == ("pass", "--quiet")
    assert given.cwd == str(work / "project/a")
    assert given.env == FrozenOrderedDict({
        "PATH": "/usr/bin",
        "XDG_CACHE_HOME": str(work / "cache"),
        "HOME": "/home/me",
        "LANG": "C",
        "EXTRA": "more",
    })
    assert read(work / "logs/lint.log") == "pass --quiet\n/usr/bin\nmore\n"


def test_a_file_changed_during_a_check_leaves_its_scope_unrecorded(
    work: Path,
) -> None:
    found = run_fake(work, fake=(check("lint", command=EDIT), check("format")))
    (lint,) = found.of("lint")
    (formatted,) = found.of("format")
    assert found.statuses() == (
        ("lint", PurePosixPath("."), "passed"),
        ("format", PurePosixPath("."), "passed"),
    )
    assert recorded(work) == FrozenOrderedDict({
        formatted.key: "python format ."
    })
    verified = run_fake(
        work,
        fake=(check("lint", command=EDIT), check("format")),
        selection=Selection(mode="verify"),
    )
    assert verified.statuses() == (
        ("lint", PurePosixPath("."), "unproven"),
        ("format", PurePosixPath("."), "recorded"),
    )
    (unproven,) = verified.of("lint")
    assert unproven.key not in {lint.key, None}
    assert (verified.status, verified.run.status) == (1, "failed")
    assert calls(work) == ("edit", "pass")


def editing(context: Context, *, selected: Sequence[str]) -> Verdict:
    assert selected == ("a", "b")
    appended("# edited\n", path=Path(context.project, "a/lib.py"))
    appended("wrote the log\n", path=Path(context.logs, "lint.log"))
    return Verdict(status=Passed())


def test_a_file_changed_in_one_package_leaves_only_it_unrecorded(
    work: Path,
) -> None:
    fake = FakeLanguage(
        declared=FrozenList((batch("lint", step=editing),)),
        folders=FrozenList(("a", "b")),
    )
    found = run_fake(work, fake=fake)
    first, second = found.checks
    assert found.statuses() == (
        ("lint", PurePosixPath("a"), "passed"),
        ("lint", PurePosixPath("b"), "passed"),
    )
    assert first.logged == second.logged
    assert first.logged is not None
    assert read(first.logged.log) == "wrote the log\n"
    assert recorded(work) == FrozenOrderedDict({second.key: "python lint b"})
    assert found.status == 0


def flaky(context: Context, *, selected: Sequence[str]) -> Verdict:
    assert not selected
    assert context.snapshot is not None
    return Verdict(status=Flaky())


def test_a_test_that_passed_on_its_retry_is_flaky_and_recorded(
    work: Path,
) -> None:
    tests = Check(name="test", scope="project", run=flaky)
    found = run_fake(work, fake=(tests,))
    (result,) = found.checks
    assert result.status == "flaky"
    assert result.logged == Logged(log=str(work / "logs/test.log"), seconds=1.0)
    assert (found.status, found.run.status) == (0, "passed")
    assert recorded(work) == FrozenOrderedDict({result.key: "python test ."})


def test_a_missing_tool_fails_the_check(work: Path) -> None:
    lint = check("lint", command=Command(argv=FrozenList((ABSENT, "check"))))
    found = run_fake(work, fake=(lint,))
    (failed,) = found.checks
    assert (failed.status, failed.reason) == (
        "failed",
        Reason(text=f"{ABSENT} not installed", fix=f"install {ABSENT}"),
    )
    assert failed.logged is None
    assert failed.key is not None
    assert (found.status, found.run.status) == (1, "failed")
    assert not recorded(work)
    assert not calls(work)


def unable(*_: object, **_options: object) -> Verdict:
    return Verdict(
        status=Skipped(
            reason=Reason(text="mutmut needs os.fork", fix="run it on Linux")
        )
    )


def nothing(*_: object, **_options: object) -> Verdict:
    return Verdict(status=Skipped(reason=Reason(text="no sources")))


def test_a_step_that_cannot_run_here_fails_when_it_names_a_fix(
    work: Path,
) -> None:
    checks = (
        Check(name="mutation", scope="project", run=unable),
        Check(name="unused", scope="project", run=nothing),
    )
    in_ci = run_fake(work, fake=checks)
    assert in_ci.statuses() == (
        ("mutation", PurePosixPath("."), "failed"),
        ("unused", PurePosixPath("."), "skipped"),
    )
    assert FrozenList(told.logged for told in in_ci.checks) == (None, None)
    assert not recorded(work)


def unselected(_: Context, *, selected: Sequence[str]) -> Verdict:
    return Verdict(status=Failed() if selected else Passed())


def test_a_package_check_runs_over_the_packages_without_a_pass(
    work: Path,
) -> None:
    folders = FrozenList(("a", "b"))
    one = FakeLanguage(
        declared=FrozenList((batch("lint", "a", step=flaky),)), folders=folders
    )
    both = FakeLanguage(
        declared=FrozenList((batch("lint", step=unselected),)), folders=folders
    )
    with pytest.raises(AssertionError):
        _ = run_fake(work, fake=one)
    assert run_fake(work, fake=both).statuses() == (
        ("lint", PurePosixPath("a"), "failed"),
        ("lint", PurePosixPath("b"), "failed"),
    )
    none = FakeLanguage(declared=FrozenList((batch("core", step=unselected),)))
    found = run_fake(work, fake=none)
    (result,) = found.checks
    assert (result.scope, result.key, result.status) == (".", None, "passed")
    assert not recorded(work)


def remaining(_: Context, *, selected: Sequence[str]) -> Verdict:
    rest = FrozenList(selected[1:])
    return (
        Verdict(status=Failed(), passed=rest)
        if rest
        else Verdict(status=Passed())
    )


def test_a_package_with_a_recorded_pass_is_left_out_of_the_next_run(
    work: Path,
) -> None:
    folders = FrozenList(("a", "b"))
    failing = FakeLanguage(
        declared=FrozenList((batch("lint", step=remaining),)), folders=folders
    )
    assert run_fake(work, fake=failing).statuses() == (
        ("lint", PurePosixPath("a"), "failed"),
        ("lint", PurePosixPath("b"), "passed"),
    )
    again = run_fake(work, fake=failing)
    assert again.statuses() == (
        ("lint", PurePosixPath("b"), "recorded"),
        ("lint", PurePosixPath("a"), "passed"),
    )
    recorded_b, ran_a = again.checks
    assert recorded_b.logged is None
    assert ran_a.logged is not None
    assert ran_a.logged.log == str(work / "logs/lint.log")
    assert FrozenList(sorted(recorded(work).values())) == (
        "python lint a",
        "python lint b",
    )


def test_a_declared_verdict_is_reported_and_nothing_runs(work: Path) -> None:
    types = Check(
        name="types",
        scope="project",
        run=Verdict(status=Skipped(reason=Reason(text="no uv.lock"))),
    )
    found = run_fake(work, fake=(types,))
    (result,) = found.checks
    assert (result.status, result.reason, result.key) == (
        "skipped",
        Reason(text="no uv.lock", fix=None),
        None,
    )
    assert found.status == 0
    assert not (work / "logs/types.log").exists()


def test_only_the_chosen_checks_run(work: Path) -> None:
    checks = (
        check("format"),
        check("lint"),
        Check(name="mutation", scope="project", run=FAIL),
    )
    found = run_fake(
        work, fake=checks, selection=Selection(checks=FrozenList(("lint",)))
    )
    assert found.statuses() == (("lint", PurePosixPath("."), "passed"),)


def test_an_unknown_check_ends_the_run_as_an_error_before_any_runs(
    work: Path,
) -> None:
    found = run_fake(
        work,
        fake=(check("lint"),),
        selection=Selection(checks=FrozenList(("typo",))),
    )
    assert not found.checks
    assert (found.status, found.run.status) == (2, "error")
    (error,) = found.run.errors
    assert "the part names the check typo" in error
    assert_lines_name_the_fix(found.run.errors)
    assert not calls(work)


def test_generated_inputs_that_cannot_be_fingerprinted_are_an_error(
    work: Path,
) -> None:
    found = run_fake(
        work,
        fake=FakeLanguage(declared=FrozenList((check("lint"),)), inputs=None),
    )
    assert not found.checks
    assert (found.status, found.run.status) == (2, "error")
    assert_lines_name_the_fix(found.run.errors)


def breaking(context: Context) -> str | None:
    return None if Path(context.project, "broken").exists() else "1"


def test_a_fingerprint_lost_during_the_run_ends_it_as_an_error(
    work: Path,
) -> None:
    lint = Check(
        name="lint",
        scope="project",
        run=Command(argv=FrozenList(("edit", "broken"))),
        version=breaking,
    )
    found = run_fake(work, fake=(lint, check("format")))
    assert found.statuses() == (
        ("lint", PurePosixPath("."), "passed"),
        ("format", PurePosixPath("."), "passed"),
    )
    lint_result, format_result = found.checks
    assert lint_result.key is not None
    assert format_result.key is None
    assert (found.status, found.run.status) == (2, "error")
    (error,) = found.run.errors
    assert "lint" in error
    assert not recorded(work)


def test_a_check_the_run_leaves_out_is_not_keyed(work: Path) -> None:
    write(work / "project/broken", text="")
    mutation = Check(
        name="mutation", scope="project", run=FAIL, version=breaking
    )
    unpicked = Check(name="types", scope="project", run=FAIL, version=breaking)
    found = run_fake(
        work,
        fake=(check("lint"), mutation, unpicked),
        selection=Selection(checks=FrozenList(("lint",))),
    )
    assert found.statuses() == (("lint", PurePosixPath("."), "passed"),)
    assert (found.status, found.run.errors) == (0, [])
    assert len(recorded(work)) == 1


def test_a_file_an_exception_names_is_read_by_both_sides(work: Path) -> None:
    write(work / "project/exceptions.toml", text=NAMED)
    write(work / "project/tests/test_core.py", text="helper = 1\n")
    write(work / "project/tests/test_other.py", text="other = 1\n")
    unused = Check(name="unused", scope="project", run=PASS, side="sources")
    verify = Selection(mode="verify")
    assert run_fake(work, fake=(unused,)).statuses() == (
        ("unused", PurePosixPath("."), "passed"),
    )
    write(work / "project/tests/test_other.py", text="other = 2\n")
    assert run_fake(work, fake=(unused,), selection=verify).statuses() == (
        ("unused", PurePosixPath("."), "recorded"),
    )
    write(work / "project/tests/test_core.py", text="helper = 2\n")
    assert run_fake(work, fake=(unused,), selection=verify).statuses() == (
        ("unused", PurePosixPath("."), "unproven"),
    )


def test_a_declared_check_is_keyed_and_recorded(work: Path) -> None:
    write(work / "project/checks.toml", text=COMMAND_CHECK)
    found = run_fake(work, fake=())
    (scrub,) = found.checks
    assert scrub.status == "passed"
    assert recorded(work) == FrozenOrderedDict({
        scrub.key: "python command scrub"
    })
    assert run_fake(work, fake=(), selection=Selection()).statuses() == (
        ("scrub", PurePosixPath("scrub"), "recorded"),
    )


def test_out_of_git_every_check_runs_unkeyed_and_the_run_says_why(
    tmp_path: Path,
) -> None:
    for folder in ("home", "project", "logs"):
        (tmp_path / folder).mkdir()
    found = run_fake(tmp_path, fake=(check("lint"),))
    (result,) = found.checks
    assert (result.status, result.key) == ("passed", None)
    assert found.status == 0
    assert found.stderr == unkept(
        GitFailure(message=f"no Git repository at {tmp_path / 'project'}")
    )
    verified = run_fake(
        tmp_path, fake=(check("lint"),), selection=Selection(mode="verify")
    )
    assert (verified.status, verified.checks) == (2, ())


def test_a_project_whose_standards_are_out_of_git_is_not_keyed_and_says_why(
    work: Path,
) -> None:
    (work / "plain").mkdir()
    fake = FakeLanguage(declared=FrozenList((check("lint"),)))
    plain = replace(started(work, fake=fake), home=str(work / "plain"))
    assert run(plain, host=host(work)) == 0
    found = told(work, status=0)
    (result,) = found.checks
    assert result.key is None
    assert found.stderr == unkept(
        GitFailure(message=f"no Git repository at {work / 'plain'}")
    )
    assert not recorded(work)


def key_of(work: Path, language: Language) -> str | None:
    fake = FakeLanguage(
        declared=FrozenList((check("lint"),)), language=language
    )
    (result,) = run_fake(work, fake=fake).checks
    return result.key


def keys_at(work: Path, *, home: Path) -> FrozenList[str | None]:
    fake = FakeLanguage(declared=FrozenList((check("lint"),)))
    begun = replace(started(work, fake=fake), home=str(home))
    status = synced_run(begun, kept=host(work))
    return FrozenList(found.key for found in told(work, status=status).checks)


def unstaged(path: Path, *, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(text, encoding="utf-8")


def test_one_standards_tree_at_two_places_gives_the_same_keys(
    work: Path,
) -> None:
    write(work / "home/checks/src/checks/read.py", text="PART = 1\n")
    write(work / "home/packages/python/config/lint.toml", text="edited = 0\n")
    elsewhere = work / "elsewhere/.standards"
    _ = copytree(work / "home", elsewhere, symlinks=True)
    unstaged(elsewhere / "checks/src/checks/leftover.py", text="PART = 2\n")
    unstaged(elsewhere / "packages/python/config/lint.log", text="scratch\n")
    assert keys_at(work, home=elsewhere) == keys_at(work, home=work / "home")


def test_an_untracked_file_in_the_project_leaves_the_key(work: Path) -> None:
    home = work / "home"
    keys = keys_at(work, home=home)
    unstaged(work / "project/.scratch-gate.log", text="first run\n")
    assert keys_at(work, home=home) == keys


def test_an_untracked_exception_leaves_the_key(work: Path) -> None:
    write(work / "project/shared.py", text="def kept() -> None: ...\n")
    tests_lint = Check(name="lint", scope="project", run=PASS, side="tests")
    fake = FakeLanguage(declared=FrozenList((tests_lint,)))
    clean = synced_run(started(work, fake=fake), kept=host(work))
    (before,) = told(work, status=clean).checks
    unstaged(
        work / "project/exceptions.toml",
        text=f'{entry("shared.py", rule="unused")}names = ["kept"]\n',
    )
    excepted = synced_run(started(work, fake=fake), kept=host(work))
    (after,) = told(work, status=excepted).checks
    assert after.key == before.key


def test_an_untracked_checks_toml_leaves_the_keys(work: Path) -> None:
    home = work / "home"
    keys = keys_at(work, home=home)
    unstaged(work / "project/checks.toml", text=COMMAND_CHECK)
    assert keys_at(work, home=home) == keys


def test_a_key_holds_the_modules_the_runner_reaches_and_its_own_package(
    work: Path,
) -> None:
    write(
        work / "home/checks/src/checks/runtime/runner.py",
        text="import checks.read\n",
    )
    for path in ("checks/src/checks/read.py", "checks/src/checks/apart.py"):
        write(work / f"home/{path}", text="PART = 1\n")
    for name in ("python", "rust", "typescript"):
        write(
            work / f"home/packages/{name}/config/lint.toml", text="edited = 0\n"
        )
    python, rust = key_of(work, "python"), key_of(work, "rust")
    assert python is not None
    assert rust is not None
    write(work / "home/checks/src/checks/apart.py", text="PART = 2\n")
    write(work / "home/checks/tests/test_read.py", text="PART = 2\n")
    write(
        work / "home/packages/typescript/config/lint.toml", text="edited = 1\n"
    )
    write(work / "home/README.md", text="edited\n")
    assert (key_of(work, "python"), key_of(work, "rust")) == (python, rust)
    write(work / "home/packages/rust/config/lint.toml", text="edited = 1\n")
    assert key_of(work, "python") == python
    edited = key_of(work, "rust")
    assert edited != rust
    write(work / "home/checks/src/checks/read.py", text="PART = 2\n")
    assert key_of(work, "python") != python
    assert key_of(work, "rust") != edited


def test_a_command_check_runs_its_arguments_with_the_pins_and_the_pinned_python_first(
    work: Path,
) -> None:
    write(work / "project/checks.toml", text=COMMAND_CHECK)
    fake = FakeLanguage(declared=FrozenList((check("lint"),)))
    begun = started(
        work,
        fake=fake,
        environment=FrozenOrderedDict({"NODE": "0.0.1", "LANG": "sv"}),
    )
    tools, seen = watched(work)
    assert run(replace(begun, tools=tools), host=host(work)) == 0
    lint, scrub = told(work, status=0).checks
    assert (scrub.kind, scrub.check, scrub.scope, scrub.status) == (
        "command",
        "scrub",
        "scrub",
        "passed",
    )
    assert scrub.logged is not None
    assert scrub.logged.log == str(work / "logs/scrub.log")
    assert (
        read(scrub.logged.log) == "scrub --check --at=26.13.1\n/pinned/bin\n\n"
    )
    _, command_check = seen.seen()
    assert command_check.cwd == str(work / "project")
    assert command_check.env == FrozenOrderedDict({
        **PINS.versions(),
        "PATH": f"/pinned/bin{pathsep}/usr/bin",
        "XDG_CACHE_HOME": str(work / "cache"),
        "LANG": "sv",
    })
    assert recorded(work) == FrozenOrderedDict({
        lint.key: "python lint .",
        scrub.key: "python command scrub",
    })
    again = run_fake(work, fake=(check("lint"),))
    assert again.statuses() == (
        ("lint", PurePosixPath("."), "recorded"),
        ("scrub", PurePosixPath("scrub"), "recorded"),
    )
    assert calls(work) == ("pass", "scrub")


def test_a_declared_check_whose_program_is_missing_fails(work: Path) -> None:
    write(
        work / "project/checks.toml",
        text=COMMAND_CHECK.replace('"scrub"', f'"{ABSENT}"'),
    )
    found = run_fake(work, fake=())
    (scrub,) = found.checks
    assert (scrub.status, scrub.reason) == (
        "failed",
        Reason(text=f"{ABSENT} not installed", fix=f"install {ABSENT}"),
    )
    assert not calls(work)


def test_a_program_is_looked_for_on_its_path_or_in_its_folder(
    work: Path,
) -> None:
    write(
        work / "project/checks.toml",
        text=COMMAND_CHECK
        + COMMAND_CHECK.replace('name = "scrub"', 'name = "local"').replace(
            '["scrub"', '["tools/scrub"'
        ),
    )
    asked: Spy[tuple[str, str]] = Spy()

    def asking(program: str, environment: Mapping[str, str]) -> str:
        asked.record((program, environment.get("PATH", "")))
        return program

    local = Command(argv=FrozenList(("bin/pass",)), cwd="a")
    fake = FakeLanguage(declared=FrozenList((check("lint", command=local),)))
    begun = started(work, fake=fake)
    tools = Tools(run=begun.tools.run, locate=asking)
    assert run(replace(begun, tools=tools), host=host(work)) == 0
    assert told(work, status=0).statuses() == (
        ("lint", PurePosixPath("."), "passed"),
        ("scrub", PurePosixPath("scrub"), "passed"),
        ("local", PurePosixPath("local"), "passed"),
    )
    command_check_path = f"/pinned/bin{pathsep}/usr/bin"
    assert asked.seen() == (
        (str(work / "project/a/bin/pass"), "/usr/bin"),
        ("scrub", command_check_path),
        (str(work / "project/tools/scrub"), command_check_path),
    )


def test_a_command_check_runs_on_the_plain_path_without_a_pinned_python(
    work: Path,
) -> None:
    write(work / "project/checks.toml", text=COMMAND_CHECK)
    fake = FakeLanguage(declared=FrozenList())
    status = run(
        started(work, fake=fake), host=replace(host(work), interpreter=None)
    )
    assert status == 0
    assert read(work / "logs/scrub.log").splitlines() == [
        "scrub --check --at=26.13.1",
        "/usr/bin",
        "",
    ]


def cloned(work: Path) -> Path:
    clone = work / "clone"
    _ = pygit2.init_repository(str(clone))
    write(clone / "app.py", text="VALUE = 1\n")
    write(clone / "a/lib.py", text="A = 1\n")
    write(clone / "b/lib.py", text="B = 1\n")
    repo = ok(repository(str(clone)))
    _ = repo.remotes.create("origin", str(work / "origin.git"))
    return clone


def test_recorded_passes_are_pushed_to_origin_at_the_end(work: Path) -> None:
    _ = pygit2.init_repository(str(work / "origin.git"), bare=True)
    repo = ok(repository(str(work / "project")))
    _ = repo.remotes.create("origin", str(work / "origin.git"))
    found = run_fake(work, fake=(check("lint"),))
    assert not found.stderr
    origin = ok(repository(str(work / "origin.git")))
    assert notes.lookup(origin) == FrozenList(recorded(work))
    fake = FakeLanguage(declared=FrozenList((check("lint"),)))
    there = replace(started(work, fake=fake), project=str(cloned(work)))
    assert synced_run(there, kept=host(work)) == 0
    assert told(work, status=0).statuses() == (
        ("lint", PurePosixPath("."), "recorded"),
    )


def test_passes_that_cannot_be_pushed_fail_the_run_and_are_named(
    work: Path,
) -> None:
    repo = ok(repository(str(work / "project")))
    _ = repo.remotes.create("origin", str(work / "missing.git"))
    found = run_fake(work, fake=(check("lint"),))
    assert found.status == 2
    assert found.stderr.startswith("git fetch failed: ")
    assert f"\n{UNSTORED}: git push failed: " in found.stderr
    ((key, message),) = recorded(work).items()
    assert found.stderr.endswith(f"\n{UNSTORED}: {key} {message}\n")
    again = run_fake(work, fake=(check("lint"),))
    assert again.status == 2
    assert again.stderr.endswith(f"\n{UNSTORED}: {key} {message}\n")


def test_a_failed_run_pushes_the_passes_recorded_before_it(work: Path) -> None:
    first = run_fake(work, fake=(check("lint"),))
    assert first.status == 0
    _ = pygit2.init_repository(str(work / "origin.git"), bare=True)
    repo = ok(repository(str(work / "project")))
    _ = repo.remotes.create("origin", str(work / "origin.git"))
    found = run_fake(work, fake=(check("lint"), check("format", command=FAIL)))
    assert found.status == 1
    assert not found.stderr
    origin = ok(repository(str(work / "origin.git")))
    assert notes.lookup(origin) == FrozenList(recorded(work))


def test_a_logged_command_writes_both_streams_to_its_log(
    tmp_path: Path,
) -> None:
    script = "import os, sys; print(os.getcwd()); sys.stderr.write(os.environ['A']); sys.exit(3)"
    log = tmp_path / "run.log"
    command = Command(
        argv=FrozenList((executable, "-c", script)),
        env=FrozenOrderedDict({"A": "given"}),
        cwd=str(tmp_path),
    )
    assert logged(SUBPROCESSES, command=command, log=str(log)) == 3
    assert read(log) == f"{tmp_path}\ngiven"
    missing = replace(command, argv=FrozenList((ABSENT,)))
    assert logged(SUBPROCESSES, command=missing, log=str(log)) == NOT_STARTED
    assert ABSENT in read(log)


PLAN: Final = Selection(mode="verify")


def workspace() -> FakeLanguage:
    return FakeLanguage(
        declared=FrozenList((
            check("format"),
            batch("lint", step=remaining),
            Check(
                name="types",
                scope="project",
                run=Verdict(status=Skipped(reason=Reason(text="no lock"))),
            ),
            check("test", command=FAIL),
        )),
        folders=FrozenList(("a", "b")),
    )


def test_verify_names_each_check_without_a_pass_and_runs_nothing(
    work: Path,
) -> None:
    write(work / "project/checks.toml", text=COMMAND_CHECK)
    fake = workspace()
    first = run_fake(work, fake=fake, selection=PLAN)
    assert first.status == 1
    assert not calls(work)
    assert not recorded(work)
    assert first.missing() == (
        "format in .",
        "lint in a",
        "lint in b",
        "test in .",
        "scrub in scrub",
    )
    _ = run_fake(work, fake=fake)
    again = run_fake(work, fake=fake, selection=PLAN)
    assert again.status == 1
    assert again.missing() == ("lint in a", "test in .")
    write(work / "project/b/lib.py", text="B = 2\n")
    changed = run_fake(work, fake=fake, selection=PLAN)
    assert changed.missing() == (
        "format in .",
        "lint in a",
        "lint in b",
        "test in .",
        "scrub in scrub",
    )


def test_a_plan_that_cannot_be_made_is_an_error_told_on_stderr(
    work: Path,
) -> None:
    unknown = replace(PLAN, checks=FrozenList(("lnt",)))
    found = run_fake(work, fake=(check("lint"),), selection=unknown)
    assert found.status == 2
    assert found.stderr.startswith("the part names the check lnt")
    assert_lines_name_the_fix(found.stderr.splitlines())
    unprintable = FakeLanguage(
        declared=FrozenList((check("lint"),)), inputs=None
    )
    lost = run_fake(work, fake=unprintable, selection=PLAN)
    assert lost.status == 2
    assert_lines_name_the_fix(lost.stderr.splitlines())
    failed = Check(
        name="core",
        scope="project",
        run=Verdict(status=Failed(reason=Reason(text="no metadata"))),
    )
    declared = run_fake(work, fake=(failed,), selection=PLAN)
    assert declared.status == 2
    assert declared.stderr.startswith("core failed without running")
    assert not calls(work)


def test_verify_needs_recorded_passes_it_can_fetch_and_read(
    work: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    assert_lines_name_the_fix((UNFETCHED, UNREAD))
    plain = tmp_path_factory.mktemp("plain")
    for folder in ("home", "project", "logs"):
        (plain / folder).mkdir()
    outside = run_fake(plain, fake=(), selection=PLAN)
    assert (outside.status, outside.stderr) == (2, f"{UNREAD}\n")
    repo = ok(repository(str(work / "project")))
    blob = repo.create_blob(b"no notes")
    _ = repo.references.create(notes.REF, blob)
    unreadable = run_fake(work, fake=(), selection=PLAN)
    assert (unreadable.status, unreadable.stderr) == (2, f"{UNREAD}\n")
    repo.references.delete(notes.REF)
    _ = repo.remotes.create("origin", str(work / "missing.git"))
    unfetched = run_fake(work, fake=(), selection=PLAN)
    assert unfetched.status == 2
    assert unfetched.stderr.startswith("git fetch failed: ")
    assert unfetched.stderr.endswith(f"\n{UNFETCHED}\n")
    _ = pygit2.init_repository(str(work / "missing.git"), bare=True)
    fetched = run_fake(work, fake=(), selection=PLAN)
    assert (fetched.status, fetched.stderr) == (0, "")


def test_verifying_an_unknown_check_ends_the_run_as_an_error(
    work: Path,
) -> None:
    unknown = Selection(mode="verify", checks=FrozenList(("lnt",)))
    found = run_fake(work, fake=(check("lint"),), selection=unknown)
    assert not found.checks
    assert (found.status, found.run.status) == (2, "error")
    assert_lines_name_the_fix(found.run.errors)


def absent(_program: str, **_: Mapping[str, str]) -> None:
    return None


def test_a_recorded_pass_needs_no_program_to_prove_it(work: Path) -> None:
    lint = FakeLanguage(declared=FrozenList((check("lint"),)))
    assert run_fake(work, fake=lint).statuses() == (
        ("lint", PurePosixPath("."), "passed"),
    )
    assert calls(work) == ("pass",)
    begun = started(work, fake=lint)
    bare = replace(begun, tools=Tools(run=begun.tools.run, locate=absent))
    status = run(bare, host=host(work))
    assert told(work, status=status).statuses() == (
        ("lint", PurePosixPath("."), "recorded"),
    )
    assert status == 0
    assert not calls(work)


def mode_run(
    work: Path, project: Path, selection: Selection | None = None
) -> Told:
    fake = FakeLanguage(declared=FrozenList(), made=FrozenList((mode,)))
    given = replace(
        started(work, fake=fake, selection=selection), project=str(project)
    )
    return told(work, status=run(given, host=host(work)))


def mode_log(found: Told) -> str:
    (result,) = found.of("mode")
    assert result.logged is not None
    return read(result.logged.log)


def staged_script(project: Path) -> Path:
    script = project / "launch now"
    write(script, text="#!/usr/bin/env python3\n")
    script.chmod(0o755)
    write(
        project / "example.txt", text="A shell script begins with\n#!/bin/sh\n"
    )
    _ = git(
        GIT, "add", "--", "launch now", "example.txt", directory=str(project)
    )
    unstaged(project / "untracked", text="#!/usr/bin/env python3\n")
    return script


def test_a_staged_script_mode_change_invalidates_the_mode_pass(
    work: Path,
) -> None:
    project = work / "project"
    script = staged_script(project)
    verify = Selection(mode="verify")
    assert mode_run(work, project).statuses() == (
        ("mode", PurePosixPath("."), "passed"),
    )
    assert mode_run(work, project, verify).status == 0
    _ = git(
        GIT, "update-index", "--chmod=-x", "launch now", directory=str(project)
    )
    assert mode_run(work, project, verify).status == 1
    unstaged(script, text="Unstaged work\n")
    failed = mode_run(work, project)
    assert failed.status == 1
    assert "git update-index --chmod=+x -- 'launch now'" in mode_log(failed)
    write(project / "exceptions.toml", text=entry("launch now", rule="mode"))
    assert mode_run(work, project).status == 0
    (project / "exceptions.toml").unlink()
    unstaged(script, text="#!/usr/bin/env python3\n")
    _ = git(
        GIT,
        "update-index",
        "--chmod=+x",
        "--",
        "launch now",
        directory=str(project),
    )
    assert mode_run(work, project).status == 0


def test_an_untracked_exception_excuses_no_staged_finding(work: Path) -> None:
    project = work / "project"
    script = staged_script(project)
    _ = git(
        GIT, "update-index", "--chmod=-x", "launch now", directory=str(project)
    )
    script.chmod(0o644)
    unstaged(project / "exceptions.toml", text=entry("launch now", rule="mode"))
    failed = mode_run(work, project)
    assert failed.status == 1
    assert "git update-index --chmod=+x -- 'launch now'" in mode_log(failed)
    _ = git(GIT, "add", "--", "exceptions.toml", directory=str(project))
    assert mode_run(work, project).status == 0


def root_script(root: Path) -> Path:
    script = root / "tools/run"
    write(script, text="#!/usr/bin/env python3\n")
    write(root / "package/README.md", text="# Package\n")
    _ = git(GIT, "config", "core.fileMode", "true", directory=str(root))
    script.chmod(0o755)
    _ = git(
        GIT, "add", "--", "tools/run", "package/README.md", directory=str(root)
    )
    return script


def test_a_nested_project_catches_a_mode_dropped_at_the_root(
    work: Path,
) -> None:
    root = work / "project"
    script = root_script(root)
    nested = root / "package"
    verify = Selection(mode="verify")
    assert mode_run(work, nested).status == 0
    script.chmod(0o644)
    assert mode_run(work, nested, verify).status == 1
    failed = mode_run(work, nested)
    assert failed.status == 1
    assert "chmod +x -- tools/run" in mode_log(failed)
    script.chmod(0o755)
    assert mode_run(work, nested).status == 0
    _ = git(GIT, "config", "core.fileMode", "false", directory=str(root))
    script.chmod(0o644)
    assert mode_run(work, nested).status == 0
    _ = git(
        GIT,
        "update-index",
        "--chmod=-x",
        "--",
        "tools/run",
        directory=str(root),
    )
    assert mode_run(work, nested).status == 1


def sleeping(context: Context, **_: Sequence[str]) -> Verdict:
    argv = FrozenList((executable, "-c", "import time; time.sleep(30)"))
    log = str(Path(context.logs, "slow.log"))
    done = logged(SUBPROCESSES, command=Command(argv=argv), log=log)
    return Verdict(status=Passed() if done == 0 else Failed())


def test_a_check_past_its_budget_fails_with_its_time_and_log(
    work: Path,
) -> None:
    slow = Check(name="slow", scope="project", run=sleeping)
    found = run_fake(work, fake=(slow,), ceiling=1)
    (result,) = found.of("slow")
    assert result.status == "failed"
    log = str(work / "logs/slow.log")
    assert result.reason is not None
    assert result.reason.text.startswith("over budget: ")
    assert result.reason.text.endswith(f"s of 1s; log: {log}")
    assert not recorded(work)


def test_a_separate_check_keeps_each_scope_it_finished_within_its_budget(
    work: Path,
) -> None:
    given: Spy[FrozenList[str]] = Spy()

    def stopping(context: Context, *, selected: Sequence[str]) -> Verdict:
        given.record(FrozenList(selected))
        if "b" in selected:
            return sleeping(context)
        return Verdict(status=Passed())

    mutation = Check(
        name="mutation",
        scope="packages",
        run=stopping,
        packages=FrozenList(("a", "b", "c")),
        separate=True,
    )
    fake = FakeLanguage(
        declared=FrozenList((mutation,)), folders=FrozenList(("a", "b", "c"))
    )
    assert run_fake(work, fake=fake, ceiling=1).statuses() == (
        ("mutation", PurePosixPath("a"), "passed"),
        ("mutation", PurePosixPath("b"), "failed"),
        ("mutation", PurePosixPath("c"), "passed"),
    )
    assert FrozenList(sorted(recorded(work).values())) == (
        "python mutation a",
        "python mutation c",
    )
    assert run_fake(work, fake=fake, ceiling=1).statuses() == (
        ("mutation", PurePosixPath("a"), "recorded"),
        ("mutation", PurePosixPath("c"), "recorded"),
        ("mutation", PurePosixPath("b"), "failed"),
    )
    assert given.seen() == (("a",), ("b",), ("c",), ("b",))


def unreadable(_: Context, **_options: Sequence[str]) -> Verdict:
    cause = UnicodeDecodeError("utf-8", b"\xe9", 0, 1, "invalid start byte")
    raise UnreadableError(path="app.py", cause=cause)


def test_a_check_that_meets_a_file_not_in_utf8_fails_naming_it(
    work: Path,
) -> None:
    found = run_fake(
        work, fake=(Check(name="read", scope="project", run=unreadable),)
    )
    (result,) = found.of("read")
    assert result.status == "failed"
    assert result.reason is not None
    assert result.reason.text.startswith("app.py is not UTF-8: ")
    assert not recorded(work)


def test_a_failed_command_without_a_reason_names_its_last_line(
    work: Path,
) -> None:
    (failing,) = run_fake(work, fake=(check("lint", command=FAIL),)).checks
    assert failing.reason == Reason(text="/usr/bin", fix=None)


@final
@record
class FixtureLanguage:
    edges: FrozenOrderedDict[str, FrozenList[str]]

    @staticmethod
    def tools(
        _standards: str, /, **_: str
    ) -> Result[FrozenList[Tool], Malformed]:
        return Ok(value=FrozenList())

    @staticmethod
    def unready(_: str, _pins: Mapping[str, str], /) -> None:
        return None

    @staticmethod
    def toolchain(_: Context, /) -> str:
        return "fixture 1.0"

    def packages(self, context: Context, /) -> FrozenOrderedDict[str, str]:
        listed = FrozenList(
            File(path=entry.path, blob=f"{entry.mode} {entry.blob}")
            for entry in project_entries(context.snapshot)
        )
        owners = FrozenOrderedDict(
            (file.path, folder)
            for file in listed
            for folder, _, _ in (file.path.partition("/"),)
            if folder in self.edges
        )
        return package_inputs(
            listed, owners=owners, edges=self.edges, excluded=()
        )

    @staticmethod
    def generated(_: Context, /) -> str | None:
        return ""

    @staticmethod
    def checks(_: Context, /) -> FrozenList[Check]:
        return FrozenList((batch("lint", step=linted),))


def linted(_: Context, *, selected: Sequence[str]) -> Verdict:
    return Verdict(status=Passed() if selected else Failed())


def mode(context: Context) -> Check:
    return next(
        check
        for check in repository_checks(
            context, policy=linted, scan=linted, rules=()
        )
        if check.name == "mode"
    )


def fixture_run(work: Path, selection: Selection) -> int:
    language = FixtureLanguage(
        edges=FrozenOrderedDict({
            "lib": FrozenList(),
            "app": FrozenList(("lib",)),
        })
    )
    found = Package(
        language="fixture",
        files=Files(files=FrozenList(), tests=FrozenList()),
        tools=language.tools,
        checks=language.checks,
        toolchain=language.toolchain,
        packages=language.packages,
    )
    return run(
        Run(
            package=found,
            selection=selection,
            project=str(work / "project"),
            home=str(work / "home"),
            pins=PINS,
            logs=str(work / "logs"),
            tools=fake_tools(work / "logs"),
            environment=FrozenOrderedDict({"PATH": "/usr/bin"}),
            languages=FrozenOrderedDict(),
        ),
        host=host(work),
    )


def test_the_core_plans_keys_records_and_verifies_a_fixture_language(
    work: Path,
) -> None:
    write(work / "project/lib/core.fx", text="lib\n")
    write(work / "project/app/main.fx", text="app\n")
    ran = told(work, status=fixture_run(work, Selection()))
    assert ran.statuses() == (
        ("lint", PurePosixPath("lib"), "passed"),
        ("lint", PurePosixPath("app"), "passed"),
    )
    assert FrozenOrderedSet(result.language for result in ran.checks) == (
        FrozenOrderedSet(("fixture",))
    )
    assert FrozenList(sorted(recorded(work).values())) == (
        "fixture lint app",
        "fixture lint lib",
    )
    verified = told(work, status=fixture_run(work, Selection(mode="verify")))
    assert verified.status == 0
    assert verified.statuses() == (
        ("lint", PurePosixPath("lib"), "recorded"),
        ("lint", PurePosixPath("app"), "recorded"),
    )
    write(work / "project/lib/core.fx", text="lib 2\n")
    unproven = told(work, status=fixture_run(work, Selection(mode="verify")))
    assert unproven.status == 1
    assert unproven.statuses() == (
        ("lint", PurePosixPath("lib"), "unproven"),
        ("lint", PurePosixPath("app"), "unproven"),
    )


def test_a_parallel_check_is_given_its_part_slot_and_every_free_one(
    work: Path,
) -> None:
    given: Spy[int] = Spy()

    def seen(context: Context, **_: Sequence[str]) -> Verdict:
        given.record(context.jobs)
        return Verdict(status=Passed())

    checks = (
        Check(name="test", scope="project", run=seen, parallel=True),
        Check(name="lint", scope="project", run=seen),
    )
    assert run_fake(work, fake=checks).status == 0
    assert given.seen() == (pool.cores(), 1)
    slots = work / "cache/standards/slots"
    with pool.granted(slots):
        assert (
            run_fake(
                work,
                fake=(
                    Check(
                        name="format", scope="project", run=seen, parallel=True
                    ),
                ),
            ).status
            == 0
        )
    assert given.seen() == (pool.cores(), 1, 1)
