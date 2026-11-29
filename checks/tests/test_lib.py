import fcntl
import json
import os
import select
import signal
import subprocess
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import dataclass
from typing import IO
lazy from collections.abc import Generator, Mapping, Sequence
lazy from pathlib import Path

import pytest
from ordered import FrozenList

from checks.core.units import pins_of
from tests.helpers import STANDARDS, assert_names_the_fix, entry

MISSING = "no-such-tool-of-the-standards"
SKIPPED = (
    f"skip {MISSING} not installed; fix: install {MISSING}, or leave the unit"
    " to CI, which runs every unit"
)
FAILED_IN_CI = f"FAIL {MISSING} not installed; fix: install {MISSING} in CI, which runs every unit"
DRIVER = f"""\
set -uo pipefail
PATH="$ROOT/bin:$PATH"
source "$STANDARDS/lib.sh"
arguments "$@"
cd "$project" || exit 2
begin python
[ -z "${{BUILD:-}}" ] || source "$STANDARDS/rust/build.sh"
units --toolchain=fixture --project=present,absent
tools_of[present]=$PRESENT_TOOL
unit present ending bash -c '[ -z "${{HOLD:-}}" ] || read -r _ <"$HOLD"; [ -z "${{LINGER:-}}" ] || {{ sleep infinity & echo $! >"$LINGER"; }}; echo ran >>"$MARKER"; [ -z "${{REWRITE:-}}" ] || echo x >>"$REWRITE"'
if [ -z "${{ONLY_PRESENT:-}}" ]; then
	unit absent ending {MISSING}
fi
finish
"""
SUITES = f"""\
[[suite]]
name = "absent-suite"
command = "{MISSING} --check"
[[suite.when]]
tier = "commit"
"""


@dataclass(frozen=True, slots=True)
class Run:
    status: int
    lines: FrozenList[str]
    errors: str


@dataclass(frozen=True, slots=True)
class Workspace:
    root: Path
    project: Path

    def run(
        self,
        *arguments: str,
        ci: bool = False,
        only_present: bool = False,
        present_tool: str = "bash",
        more: Sequence[str] = (),
    ) -> Run:
        done = subprocess.run(
            self.command(
                arguments,
                ci=ci,
                only_present=only_present,
                present_tool=present_tool,
                more=more,
            ),
            capture_output=True,
            text=True,
            check=False,
        )
        return Run(
            done.returncode, FrozenList(done.stdout.splitlines()), done.stderr
        )

    def start_commit_in_own_group(self, *more: str) -> subprocess.Popen[str]:
        return subprocess.Popen(
            self.command(
                ("commit", "--no-cache"), only_present=True, more=more
            ),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )

    def command(
        self,
        arguments: Sequence[str],
        *,
        ci: bool = False,
        only_present: bool = False,
        present_tool: str = "bash",
        more: Sequence[str] = (),
    ) -> FrozenList[str]:
        settings = (
            f"STANDARDS={STANDARDS}",
            f"STANDARDS_CACHE={self.root / 'cache'}",
            f"MARKER={self.root / 'marker'}",
            f"ROOT={self.root}",
            f"PRESENT_TOOL={present_tool}",
            *(("CI=true",) if ci else ()),
            *(("ONLY_PRESENT=1",) if only_present else ()),
            *more,
        )
        return FrozenList((
            "env",
            "-u",
            "CI",
            "-u",
            "STANDARDS_LOCAL_TIERS",
            *settings,
            "bash",
            str(self.root / "driver.sh"),
            *arguments,
            str(self.project),
        ))

    def holding_fifo(self, name: str) -> tuple[Path, str]:
        fifo = self.root / name
        os.mkfifo(fifo)
        return fifo, f"HOLD={fifo}"

    def runs(self) -> int:
        marker = self.root / "marker"
        return len(marker.read_text().splitlines()) if marker.exists() else 0

    def pushed(self) -> str:
        return git(self.root / "origin.git", "notes", "--ref=checks", "list")


def git(directory: Path, *arguments: str) -> str:
    return subprocess.run(
        ("git", "-C", str(directory), *arguments),
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def outcome(run: Run, unit: str) -> FrozenList[str]:
    return FrozenList(
        " ".join(line.split()[1:])
        for line in run.lines
        if line.split()[:1] == [unit]
    )


@pytest.fixture
def workspace(tmp_path: Path) -> Workspace:
    project = tmp_path / "project"
    project.mkdir()
    _ = (tmp_path / "driver.sh").write_text(DRIVER)
    _ = git(tmp_path, "init", "-q", "--bare", "origin.git")
    _ = git(project, "init", "-q")
    for setting in (
        ("user.name", "fixture"),
        ("user.email", "fixture@example.com"),
    ):
        _ = git(project, "config", *setting)
    _ = git(project, "remote", "add", "origin", str(tmp_path / "origin.git"))
    _ = (project / "checks.toml").write_text(SUITES)
    _ = git(project, "add", "-A")
    _ = git(project, "commit", "-q", "-m", "fixture")
    return Workspace(tmp_path, project)


def test_a_unit_whose_tool_is_missing_is_skipped_outside_ci(
    workspace: Workspace,
) -> None:
    run = workspace.run("commit")
    assert run.status == 0
    assert outcome(run, "absent") == (SKIPPED,)
    assert outcome(run, "absent-suite") == (SKIPPED,)
    assert_names_the_fix(SKIPPED.removeprefix("skip "))


def test_in_ci_a_unit_whose_tool_is_missing_fails(workspace: Workspace) -> None:
    run = workspace.run("commit", ci=True)
    assert run.status == 1
    assert outcome(run, "absent") == (FAILED_IN_CI,)
    assert outcome(run, "absent-suite") == (FAILED_IN_CI,)
    assert_names_the_fix(FAILED_IN_CI.removeprefix("FAIL "))
    assert outcome(run, "present") == ("ok",)


def test_a_pass_is_recorded_and_pushed_to_origin(workspace: Workspace) -> None:
    assert workspace.run("commit", only_present=True).status == 0
    again = workspace.run("commit", only_present=True)
    assert outcome(again, "present") == ("ok passed (recorded)",)
    assert workspace.runs() == 1
    assert len(workspace.pushed().splitlines()) == 1


def test_verify_refuses_a_unit_without_a_recorded_pass_and_runs_nothing(
    workspace: Workspace,
) -> None:
    _ = workspace.run("commit")
    run = workspace.run("commit", "--verify")
    assert run.status == 1
    assert outcome(run, "present") == ("ok passed (recorded)",)
    (absent,) = outcome(run, "absent")
    assert absent.startswith("FAIL no recorded pass of . under ")
    assert len(absent.split()[-1]) == 40
    (suite,) = outcome(run, "absent-suite")
    assert suite.startswith("FAIL no recorded pass of absent-suite under ")
    assert workspace.runs() == 1


def test_verify_prints_a_missing_line_for_each_unit_without_a_recorded_pass(
    workspace: Workspace,
) -> None:
    _ = (workspace.project / "checks.toml").unlink()
    _ = workspace.run("commit")
    run = workspace.run("commit", "--verify")
    missing = [line for line in run.lines if line.startswith("missing ")]
    (absent,) = missing
    word, scope, unit, key = absent.split(" ")
    assert (word, scope, unit) == ("missing", ".", "absent")
    assert len(key) == 40
    assert f"{int(key, 16):040x}" == key


def test_verify_passes_a_tree_whose_every_unit_passed(
    workspace: Workspace,
) -> None:
    _ = (workspace.project / "checks.toml").unlink()
    assert workspace.run("commit", "--verify", only_present=True).status == 1
    assert workspace.runs() == 0
    assert workspace.run("commit", only_present=True).status == 0
    assert workspace.run("commit", "--verify", only_present=True).status == 0
    assert workspace.runs() == 1


def test_verify_needs_the_recorded_passes(workspace: Workspace) -> None:
    run = workspace.run("commit", "--verify", "--no-cache")
    assert run.status == 2
    assert workspace.runs() == 0


def test_a_selection_runs_its_checks_and_every_suite(
    workspace: Workspace,
) -> None:
    run = workspace.run("commit", "--checks=present")
    assert run.status == 0
    assert outcome(run, "present") == ("ok",)
    assert outcome(run, "absent") == ()
    alone = workspace.run("commit", "--checks=")
    assert outcome(alone, "present") == ()
    assert outcome(alone, "absent-suite") == (SKIPPED,)
    assert workspace.runs() == 1


def test_a_selection_naming_no_check_stops_before_any_unit(
    workspace: Workspace,
) -> None:
    run = workspace.run("commit", "--checks=present,prsent")
    assert run.status == 2
    assert "--checks names prsent" in run.errors
    assert workspace.runs() == 0


def test_verify_misses_only_the_selected_units_and_the_suites(
    workspace: Workspace,
) -> None:
    run = workspace.run("commit", "--verify", "--checks=present")
    assert run.status == 1
    assert [
        line.split(" ")[1:3]
        for line in run.lines
        if line.startswith("missing ")
    ] == [[".", "present"], ["absent-suite", "absent-suite"]]


SUITE_PAIR = """\
[[suite]]
name = "first"
command = "echo first >>$MARKER"
[[suite.when]]
tier = "commit"
[[suite]]
name = "second"
command = "echo second >>$MARKER"
[[suite.when]]
tier = "commit"
"""


def test_a_named_suite_runs_alone_and_a_missing_one_fails(
    workspace: Workspace,
) -> None:
    _ = (workspace.project / "checks.toml").write_text(SUITE_PAIR)
    assert workspace.run("commit", "--checks=", "--suite=second").status == 0
    assert (workspace.root / "marker").read_text() == "second\n"
    run = workspace.run("commit", "--checks=", "--suite=missing")
    assert run.status == 1
    (failure,) = outcome(run, "suites")
    assert failure.startswith("FAIL no suite missing at commit; fix: ")


def test_a_unit_needs_its_declared_tool_only_to_run(
    workspace: Workspace,
) -> None:
    _ = (workspace.project / "checks.toml").unlink()
    missing = workspace.run(
        "commit", ci=True, only_present=True, present_tool=MISSING
    )
    assert missing.status == 1
    assert outcome(missing, "present") == (FAILED_IN_CI,)
    assert workspace.run("commit", only_present=True).status == 0
    recorded = workspace.run(
        "commit", ci=True, only_present=True, present_tool=MISSING
    )
    assert recorded.status == 0
    assert outcome(recorded, "present") == ("ok passed (recorded)",)


STEP_SUITE = """\
[[suite]]
name = "step-suite"
command = "true"
[[suite.when]]
tier = "step"
"""
LOCAL_TIERS = "STANDARDS_LOCAL_TIERS=1"


@pytest.fixture
def stepped(workspace: Workspace) -> Workspace:
    _ = (workspace.project / "checks.toml").write_text(STEP_SUITE)
    return workspace


def test_with_no_tier_only_the_commit_units_run(stepped: Workspace) -> None:
    run = stepped.run(only_present=True, more=(LOCAL_TIERS,))
    assert run.status == 0
    assert outcome(run, "present") == ("ok",)
    assert outcome(run, "step-suite") == ()
    assert run.lines[-1].startswith("tier: commit,")


@pytest.mark.parametrize("tier", ["step", "release"])
def test_a_local_tier_outside_ci_stops_before_any_unit(
    stepped: Workspace, tier: str
) -> None:
    temporary = stepped.root / "tmp"
    temporary.mkdir()
    run = stepped.run(tier, only_present=True, more=(f"TMPDIR={temporary}",))
    assert run.status == 2
    assert run.lines == ()
    assert f"{tier} runs only in CI" in run.errors
    assert LOCAL_TIERS in run.errors
    assert stepped.runs() == 0
    assert list(temporary.iterdir()) == []


@pytest.mark.parametrize("allowance", [LOCAL_TIERS, "CI=true"])
def test_step_runs_where_local_tiers_are_allowed_or_in_ci(
    stepped: Workspace, allowance: str
) -> None:
    run = stepped.run("step", only_present=True, more=(allowance,))
    assert run.status == 0
    assert outcome(run, "present") == ("ok",)
    assert outcome(run, "step-suite") == ("ok",)


def test_dry_runs_of_step_need_no_allowance(stepped: Workspace) -> None:
    allowed = stepped.run("step", only_present=True, more=(LOCAL_TIERS,))
    assert allowed.status == 0
    assert stepped.run("step", "--verify", only_present=True).status == 0
    assert stepped.run("step", "--affected", only_present=True).status == 0
    assert stepped.runs() == 1


def waiting_line_or_stderr(run: subprocess.Popen[str]) -> str:
    assert run.stderr is not None
    stream: IO[str] = run.stderr
    lines: list[str] = []
    while line := stream.readline():
        if "waiting" in line:
            return line
        lines.append(line)
    return "".join(lines)


def test_a_second_run_waits_for_the_holder_of_the_lock(
    workspace: Workspace,
) -> None:
    fifo, hold = workspace.holding_fifo("hold")
    first = workspace.start_commit_in_own_group(hold)
    with fifo.open("w") as release:
        second = workspace.start_commit_in_own_group()
        line = waiting_line_or_stderr(second)
        assert f"pid {first.pid}" in line
        assert f"project {workspace.project}" in line
        assert workspace.runs() == 0
        _ = release.write("go\n")
    assert first.wait() == 0
    _, errors = second.communicate()
    assert second.returncode == 0, errors
    assert workspace.runs() == 2


def test_a_holder_killed_with_sigkill_frees_the_lock(
    workspace: Workspace,
) -> None:
    killed_fifo, killed_hold = workspace.holding_fifo("killed")
    killed = workspace.start_commit_in_own_group(killed_hold)
    with killed_fifo.open("w"):
        os.killpg(killed.pid, signal.SIGKILL)
        assert killed.wait() == -signal.SIGKILL
    fifo, hold = workspace.holding_fifo("hold")
    after = workspace.start_commit_in_own_group(hold)
    with fifo.open("w") as release:
        third = workspace.start_commit_in_own_group()
        assert f"pid {after.pid}" in waiting_line_or_stderr(third)
        _ = release.write("go\n")
    assert after.wait() == 0
    assert third.wait() == 0
    assert workspace.runs() == 2


def test_a_process_a_unit_leaves_running_does_not_hold_the_lock(
    workspace: Workspace,
) -> None:
    linger = workspace.root / "linger"
    first = workspace.start_commit_in_own_group(f"LINGER={linger}")
    _, errors = first.communicate()
    assert first.returncode == 0, errors
    try:
        second = workspace.start_commit_in_own_group()
        assert "holds" not in waiting_line_or_stderr(second)
    finally:
        os.kill(int(linger.read_text()), signal.SIGKILL)
    assert second.wait() == 0
    assert workspace.runs() == 2


def test_a_run_waiting_on_an_empty_lock_file_names_an_unknown_run(
    workspace: Workspace,
) -> None:
    file = workspace.root / "cache/run.lock"
    file.parent.mkdir()
    with file.open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        run = workspace.start_commit_in_own_group()
        line = waiting_line_or_stderr(run)
        fcntl.flock(held, fcntl.LOCK_UN)
    assert line.startswith("an unknown run holds ")
    assert run.wait() == 0


SCCACHE_LEAVING_ITS_SERVER_PID_IN_LINGER = """\
#!/usr/bin/env bash
sleep infinity &
echo $! >"$LINGER"
"""


def test_a_server_build_sh_starts_after_the_lock_does_not_hold_it(
    workspace: Workspace,
) -> None:
    fake = workspace.root / "bin/sccache"
    fake.parent.mkdir()
    _ = fake.write_text(SCCACHE_LEAVING_ITS_SERVER_PID_IN_LINGER, newline="\n")
    fake.chmod(0o755)
    linger = workspace.root / "linger"
    first = workspace.start_commit_in_own_group(
        "BUILD=1", "RUSTC_WRAPPER=", f"LINGER={linger}"
    )
    _, errors = first.communicate()
    assert first.returncode == 0, errors
    try:
        second = workspace.start_commit_in_own_group()
        assert "holds" not in waiting_line_or_stderr(second)
    finally:
        os.kill(int(linger.read_text()), signal.SIGKILL)
    assert second.wait() == 0
    assert workspace.runs() == 2


PYTHON_SUITE = """\
[[suite]]
name = "python"
command = "python3 -V"
tools = ["PYTHON"]
[[suite.when]]
tier = "commit"
"""


def test_a_suite_runs_the_pinned_python(workspace: Workspace) -> None:
    pins = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
    other = workspace.root / "bin/python3"
    other.parent.mkdir()
    _ = other.write_text("#!/bin/sh\necho Python 3.0.1\n")
    other.chmod(0o755)
    _ = (workspace.project / "checks.toml").write_text(PYTHON_SUITE)
    run = workspace.run("commit", only_present=True)
    assert outcome(run, "python") == (f"ok Python {pins['PYTHON']}",)


def test_a_pass_whose_project_changed_while_it_ran_is_not_recorded(
    workspace: Workspace,
) -> None:
    changed = f"REWRITE={workspace.project / 'rewritten.txt'}"
    run = workspace.run("commit", only_present=True, more=(changed,))
    assert outcome(run, "present") == ("ok",)
    assert not workspace.pushed()
    again = workspace.run("commit", only_present=True)
    assert outcome(again, "present") == ("ok",)
    assert workspace.runs() == 2


PACKAGES = """\
set -uo pipefail
source "$STANDARDS/lib.sh"
arguments "$@"
cd "$project" || exit 2
begin rust
cp "$ROOT/metadata.json" "$logs/metadata.json"
units --toolchain=fixture "--metadata=$(native "$logs/metadata.json")" --package=lint
lint() { echo ran >>"$MARKER"; }
batch lint ending lint "${members[@]}"
finish
"""


FAILING_UNITS_CHECK = """\
set -uo pipefail
source "$STANDARDS/lib.sh"
arguments "$@"
cd "$project" || exit 2
begin python
checks() { return 1; }
units --toolchain=fixture
finish
"""


def test_a_failed_units_check_names_its_log(workspace: Workspace) -> None:
    _ = (workspace.project / "checks.toml").unlink()
    _ = (workspace.root / "driver.sh").write_text(
        FAILING_UNITS_CHECK, newline="\n"
    )
    run = workspace.run("commit")
    assert run.status == 1
    (failure,) = outcome(run, "units")
    wrong, _, log = failure.partition("; fix: read ")
    assert wrong == "FAIL the units check failed"
    assert log.endswith("/units.log")
    assert_names_the_fix(failure)


@pytest.fixture
def packages(workspace: Workspace) -> Workspace:
    root = workspace.project.as_posix()
    _ = (workspace.root / "driver.sh").write_text(PACKAGES, newline="\n")
    _ = (workspace.root / "metadata.json").write_text(
        json.dumps({
            "workspace_root": root,
            "packages": [
                {
                    "name": "core",
                    "manifest_path": f"{root}/crates/core/Cargo.toml",
                    "dependencies": [],
                },
                {
                    "name": "app",
                    "manifest_path": f"{root}/crates/app/Cargo.toml",
                    "dependencies": [{"path": f"{root}/crates/core"}],
                },
            ],
        })
    )
    for name in ("core", "app"):
        (workspace.project / "crates" / name).mkdir(parents=True)
        _ = (workspace.project / "crates" / name / "lib.rs").write_text("")
    _ = (workspace.project / "checks.toml").unlink()
    return workspace


def affected(workspace: Workspace) -> FrozenList[str]:
    run = workspace.run("commit", "--affected")
    assert run.status == 0
    return run.lines


def test_affected_lists_the_changed_packages_and_their_dependents(
    packages: Workspace,
) -> None:
    assert affected(packages) == ("core", "app")
    assert packages.run("commit").status == 0
    assert affected(packages) == ()
    _ = (packages.project / "crates/core/lib.rs").write_text("changed")
    assert affected(packages) == ("core", "app")
    assert packages.run("commit").status == 0
    _ = (packages.project / "crates/app/lib.rs").write_text("changed")
    assert affected(packages) == ("app",)
    assert packages.runs() == 2


def test_affected_lists_the_suites_without_a_recorded_pass(
    workspace: Workspace,
) -> None:
    _ = (workspace.project / "checks.toml").write_text(SUITE_PAIR)
    assert affected(workspace) == ("first", "second")
    assert (
        workspace.run("commit", "--suite=first", only_present=True).status == 0
    )
    assert affected(workspace) == ("second",)


def test_a_package_check_outside_the_selection_runs_nothing(
    packages: Workspace,
) -> None:
    assert packages.run("commit", "--checks=").status == 0
    assert packages.runs() == 0
    assert affected(packages) == ("core", "app")


def test_affected_and_verify_are_not_run_together(workspace: Workspace) -> None:
    assert workspace.run("commit", "--affected", "--verify").status == 2


FAKE_SCCACHE = """\
#!/bin/sh
echo "$@" >>"$CALLS"
exit 2
"""


def source_build(root: Path, *settings: str) -> str:
    fake = root / "bin/sccache"
    fake.parent.mkdir()
    _ = fake.write_text(FAKE_SCCACHE, newline="\n")
    fake.chmod(0o755)
    return subprocess.run(
        (
            "env",
            "-u",
            "RUSTC_WRAPPER",
            f"BIN={root / 'bin'}",
            f"CALLS={root / 'calls'}",
            f"BUILD={STANDARDS / 'rust/build.sh'}",
            *settings,
            "bash",
            "-c",
            'PATH="$BIN:$PATH"; source "$BUILD" && echo "$RUSTC_WRAPPER"',
        ),
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def test_setting_the_sccache_wrapper_starts_its_server(tmp_path: Path) -> None:
    assert source_build(tmp_path) == "sccache\n"
    assert (tmp_path / "calls").read_text() == "--start-server\n"


def test_a_wrapper_the_caller_set_starts_no_server(tmp_path: Path) -> None:
    assert source_build(tmp_path, "RUSTC_WRAPPER=other") == "other\n"
    assert not (tmp_path / "calls").exists()


UVX_RUNNING_NOTHING = "#!/bin/sh\n"
LIBRARY = "def helper():\n    return 1\n\n\ndef stale():\n    return 2\n"
USER = "from app.library import helper\n\nhelper()\n\n\ndef dead():\n    return 3\n"


def write(project: Path, files: Mapping[str, str]) -> None:
    for path, text in files.items():
        (project / path).parent.mkdir(parents=True, exist_ok=True)
        _ = (project / path).write_text(text, newline="\n")


def python_run(
    tmp_path: Path,
    files: Mapping[str, str],
    untracked: Mapping[str, str],
    checkout: str = "project",
    arguments: Sequence[str] = ("commit", "--no-cache"),
) -> Run:
    project = tmp_path / checkout
    write(project, files)
    _ = git(project, "init", "-q")
    _ = git(project, "add", "-A")
    write(project, untracked)
    uvx = tmp_path / "bin/uvx"
    uvx.parent.mkdir(exist_ok=True)
    if not uvx.exists():
        _ = uvx.write_text(UVX_RUNNING_NOTHING, newline="\n")
        uvx.chmod(0o755)
    done = subprocess.run(
        ("bash", str(STANDARDS / "python/check.sh"), *arguments),
        cwd=project,
        capture_output=True,
        text=True,
        check=False,
        env={
            **os.environ,
            "PATH": f"{uvx.parent}:{os.environ['PATH']}",
            "STANDARDS_CACHE": str(tmp_path / "cache"),
        },
    )
    return Run(done.returncode, FrozenList(done.stdout.splitlines()), "")


def python_check(
    tmp_path: Path,
    files: Mapping[str, str],
    untracked: Mapping[str, str] | None = None,
) -> FrozenList[str]:
    return outcome(python_run(tmp_path, files, untracked or {}), "unused")


def test_a_unit_outside_the_selection_prints_no_line(tmp_path: Path) -> None:
    files = {"app/__init__.py": "", "app/library.py": LIBRARY}
    run = python_run(
        tmp_path, files, {}, arguments=("commit", "--checks=unused")
    )
    assert outcome(run, "types") == ()
    assert outcome(run, "unused") == ("FAIL 2 findings",)


def test_vulture_reads_the_uses_in_a_file_excepted_from_unused(
    tmp_path: Path,
) -> None:
    files = {
        "app/__init__.py": "",
        "app/library.py": LIBRARY,
        "app/user.py": USER,
        "exceptions.toml": entry("app/user.py", "unused"),
    }
    assert python_check(tmp_path, files) == ("FAIL 1 findings",)


def test_no_finding_left_after_the_excepted_files_passes(
    tmp_path: Path,
) -> None:
    files = {
        "app/__init__.py": "",
        "app/library.py": LIBRARY,
        "app/user.py": USER,
        "exceptions.toml": entry("app/**", "unused"),
    }
    assert python_check(tmp_path, files) == ("ok 0 findings",)


def test_a_project_s_vulture_config_does_not_relax_unused(
    tmp_path: Path,
) -> None:
    files = {
        "app/__init__.py": "",
        "app/library.py": LIBRARY,
        "app/user.py": "from app.library import helper\n\nhelper()\n",
        "pyproject.toml": '[tool.vulture]\nignore_names = ["stale"]\n',
    }
    assert python_check(tmp_path, files) == ("FAIL 1 findings",)


def test_an_unfetched_actionlint_fails_workflows_naming_its_url(
    tmp_path: Path,
) -> None:
    pin = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))[
        "ACTIONLINT"
    ]
    write(tmp_path, {"bin/uvx": "#!/bin/sh\nexit 2\n"})
    (tmp_path / "bin/uvx").chmod(0o755)
    run = python_run(
        tmp_path,
        {".github/workflows/ci.yml": "on: push\n"},
        {},
        arguments=("commit", "--no-cache", "--checks=workflows"),
    )
    url = f"https://pypi.org/project/actionlint-py/{pin}/"
    assert outcome(run, "workflows") == (
        f"FAIL actionlint {pin} not fetched from {url}",
    )


def test_a_project_without_workflows_skips_workflows(tmp_path: Path) -> None:
    run = python_run(tmp_path, {"README.md": "x\n"}, {})
    assert outcome(run, "workflows") == (
        "skip no workflows in .github/workflows",
    )


EXTRA = "def never_called():\n    return 1\n"


def test_a_python_file_s_all_fails_exceptions(tmp_path: Path) -> None:
    files = {
        "src/ordered/__init__.py": "",
        "src/ordered/extra.py": EXTRA + '\n\n__all__ = ("never_called",)\n',
    }
    run = python_run(tmp_path, files, {})
    logs = Path(run.lines[-1].rpartition("logs: ")[2])
    assert outcome(run, "exceptions")[0].startswith("FAIL")
    assert (
        "src/ordered/extra.py: __all__ "
        in (logs / "exceptions.log").read_text()
    )


def test_unused_reads_an_untracked_file(tmp_path: Path) -> None:
    files = {"src/ordered/__init__.py": ""}
    untracked = {"src/ordered/extra.py": EXTRA.replace("never", "_never")}
    assert python_check(tmp_path, files, untracked) == ("FAIL 1 findings",)


ABLE = """\
def test_never_called():
    return 1


class NeverTested:
    pass
"""


def test_test_names_in_a_source_fail_unused_under_a_test_checkout(
    tmp_path: Path,
) -> None:
    files = {"src/ordered/__init__.py": "", "src/ordered/able.py": ABLE}
    run = python_run(tmp_path, files, {}, "test/project")
    assert outcome(run, "unused") == ("FAIL 2 findings",)


def test_a_test_function_pytest_never_collects_fails_unused_tests(
    tmp_path: Path,
) -> None:
    files = {
        "tests/__init__.py": "",
        "tests/helpers.py": "def test_never_collected():\n    return 1\n",
    }
    run = python_run(tmp_path, files, {})
    assert outcome(run, "unused-tests") == ("FAIL 1 findings",)


NOQA_IN_STRINGS = """\
MARKER = "# noqa"


def quiet(marker: str = "# noqa") -> str:
    return marker
"""


def test_a_noqa_inside_a_string_hides_nothing_from_unused(
    tmp_path: Path,
) -> None:
    files = {"src/pkg/__init__.py": "", "src/pkg/extra.py": NOQA_IN_STRINGS}
    assert python_check(tmp_path, files) == ("FAIL 2 findings",)


def test_a_dead_private_variable_fails_unused(tmp_path: Path) -> None:
    files = {
        "src/pkg/__init__.py": "",
        "src/pkg/extra.py": "_PRIVATE_DEAD = 1\n",
    }
    assert python_check(tmp_path, files) == ("FAIL 1 findings",)


IGNORED_ARGUMENTS = """\
def handle(_event: int, _: int) -> int:
    return 1


_ = handle(1, 2)
"""


def test_an_underscore_argument_passes_unused(tmp_path: Path) -> None:
    files = {"src/pkg/__init__.py": "", "src/pkg/extra.py": IGNORED_ARGUMENTS}
    assert python_check(tmp_path, files) == ("ok 0 findings",)


UNCOLLECTED_TESTS = """\
class Helper:
    def test_method(self):
        pass


def outer():
    def test_inner():
        pass
"""


def test_test_names_pytest_never_collects_fail_unused_tests(
    tmp_path: Path,
) -> None:
    files = {"tests/__init__.py": "", "tests/test_mod.py": UNCOLLECTED_TESTS}
    run = python_run(tmp_path, files, {})
    assert outcome(run, "unused-tests") == ("FAIL 4 findings",)


def test_a_vulture_error_fails_the_unused_unit(tmp_path: Path) -> None:
    files = {
        "app/__init__.py": "",
        "app/broken.py": "def (:\n",
        "exceptions.toml": entry("app/**", "unused"),
    }
    assert python_check(tmp_path, files) == ("FAIL 0 findings",)


PRELUDE = """\
set -uo pipefail
source "$LIB"
logs="$FIXTURE/logs"
mkdir -p "$logs"
lock
"""


@contextmanager
def running(
    root: Path, script: str, *settings: str
) -> Generator[subprocess.Popen[str]]:
    run = subprocess.Popen(
        (
            "env",
            "-u",
            "STANDARDS_RUN_SLOTS",
            f"LIB={STANDARDS / 'lib.sh'}",
            f"STANDARDS_CACHE={root / 'cache'}",
            f"FIXTURE={root}",
            *settings,
            "bash",
            "-c",
            PRELUDE + script,
        ),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        yield run
    finally:
        with suppress(ProcessLookupError):
            os.killpg(run.pid, signal.SIGKILL)
        _ = run.communicate(timeout=5)


def test_a_unit_can_run_a_nested_checker(tmp_path: Path) -> None:
    _ = (tmp_path / "child.sh").write_text(PRELUDE + "echo acquired\n")
    with running(
        tmp_path,
        'step nested ending bash "$FIXTURE/child.sh"\nexit "${#failed[@]}"\n',
    ) as run:
        assert run.wait(timeout=5) == 0
    assert (tmp_path / "logs/nested.log").read_text() == "acquired\n"


@contextmanager
def channel(root: Path, name: str, mode: str) -> Generator[IO[str]]:
    path = root / name
    os.mkfifo(path)
    with os.fdopen(os.open(path, os.O_RDWR), mode) as stream:
        yield stream


def received(stream: IO[str]) -> str:
    ready, _, _ = select.select((stream,), (), (), 5)
    assert ready, "checker did not reach the expected lock boundary"
    return stream.readline().strip()


def release(stream: IO[str]) -> None:
    _ = stream.write("go\n")
    stream.flush()


def test_a_nested_checker_still_blocks_an_unrelated_run(tmp_path: Path) -> None:
    _ = (tmp_path / "child.sh").write_text(
        PRELUDE
        + 'echo acquired >"$FIXTURE/events"\n'
        + 'read -r _ <"$FIXTURE/release"\n'
    )
    with (
        channel(tmp_path, "events", "r") as events,
        channel(tmp_path, "release", "w") as gate,
        running(
            tmp_path, 'step nested ending bash "$FIXTURE/child.sh"\n'
        ) as outer,
    ):
        assert received(events) == "acquired"
        with running(tmp_path, "true\n") as unrelated:
            assert unrelated.stderr is not None
            assert f"pid {outer.pid}" in received(unrelated.stderr)
            release(gate)
            assert outer.wait(timeout=5) == 0
            assert unrelated.wait(timeout=5) == 0


@pytest.mark.parametrize(
    "settings", [FrozenList(()), FrozenList(("STANDARDS_RUN_SLOTS=2",))]
)
def test_nested_siblings_wait_for_each_other(
    tmp_path: Path, settings: FrozenList[str]
) -> None:
    _ = (tmp_path / "first.sh").write_text(
        PRELUDE
        + 'echo first >"$FIXTURE/events"\n'
        + 'read -r _ <"$FIXTURE/release"\n'
    )
    _ = (tmp_path / "second.sh").write_text(
        PRELUDE + 'echo second >"$FIXTURE/events"\n'
    )
    _ = (tmp_path / "siblings.sh").write_text(
        """\
bash "$FIXTURE/first.sh" &
read -r _ <"$FIXTURE/launch"
bash "$FIXTURE/second.sh" 2>"$FIXTURE/events"
wait
"""
    )
    with (
        channel(tmp_path, "events", "r") as events,
        channel(tmp_path, "release", "w") as gate,
        channel(tmp_path, "launch", "w") as launch,
        running(
            tmp_path,
            'step siblings ending bash "$FIXTURE/siblings.sh"\n',
            *settings,
        ) as outer,
    ):
        assert received(events) == "first"
        release(launch)
        blocked = received(events)
        assert "/nested/" in blocked
        assert "waiting" in blocked
        release(gate)
        assert received(events) == "second"
        assert outer.wait(timeout=5) == 0


HELD = 'echo held >"$FIXTURE/events"\nread -r _ <"$FIXTURE/release"\n'


def test_with_two_slots_two_runs_hold_at_once_and_a_third_waits(
    tmp_path: Path,
) -> None:
    slots = "STANDARDS_RUN_SLOTS=2"
    with (
        channel(tmp_path, "events", "r") as events,
        channel(tmp_path, "release", "w") as gate,
        running(tmp_path, HELD, slots) as first,
    ):
        assert received(events) == "held"
        with running(tmp_path, HELD, slots) as second:
            assert received(events) == "held"
            with running(tmp_path, HELD, slots) as third:
                assert third.stderr is not None
                waiting = received(third.stderr)
                assert f"pid {first.pid}" in waiting
                assert f"pid {second.pid}" in waiting
                assert "/run.lock;" in waiting
                assert "/run.1.lock;" in waiting
                release(gate)
                assert received(events) == "held"
                release(gate)
                release(gate)
                assert first.wait(timeout=5) == 0
                assert second.wait(timeout=5) == 0
                assert third.wait(timeout=5) == 0


@pytest.mark.parametrize(
    "settings", [FrozenList(()), FrozenList(("STANDARDS_RUN_SLOTS=1",))]
)
def test_with_one_slot_a_second_run_waits_on_the_one_lock(
    tmp_path: Path, settings: FrozenList[str]
) -> None:
    with (
        channel(tmp_path, "events", "r") as events,
        channel(tmp_path, "release", "w") as gate,
        running(tmp_path, HELD, *settings) as first,
    ):
        assert received(events) == "held"
        with running(tmp_path, HELD, *settings) as second:
            assert second.stderr is not None
            waiting = received(second.stderr)
            assert f"pid {first.pid}" in waiting
            assert "/run.lock;" in waiting
            release(gate)
            assert received(events) == "held"
            release(gate)
            assert first.wait(timeout=5) == 0
            assert second.wait(timeout=5) == 0
    assert sorted(path.name for path in (tmp_path / "cache").iterdir()) == [
        "run.lock"
    ]


@pytest.mark.parametrize("count", ["0", "two", "-1"])
def test_a_slot_count_that_is_not_a_positive_number_stops_the_run(
    tmp_path: Path, count: str
) -> None:
    with running(tmp_path, "true\n", f"STANDARDS_RUN_SLOTS={count}") as run:
        _, errors = run.communicate(timeout=5)
    assert run.returncode == 2
    assert f"STANDARDS_RUN_SLOTS={count} is not" in errors
    assert_names_the_fix(errors)


@pytest.mark.parametrize("owner_alive", [True, False])
def test_a_daemon_cannot_reuse_a_finished_units_context(
    tmp_path: Path, *, owner_alive: bool
) -> None:
    _ = (tmp_path / "daemon.sh").write_text(
        'read -r _ <"$FIXTURE/launch"\n'
        + PRELUDE
        + 'echo acquired >"$FIXTURE/events"\n'
    )
    _ = (tmp_path / "unit.sh").write_text(
        'bash "$FIXTURE/daemon.sh" >/dev/null 2>"$FIXTURE/events" &\n'
    )
    held = 'echo held >"$FIXTURE/events"\nread -r _ <"$FIXTURE/release"\n'
    with (
        channel(tmp_path, "events", "r") as events,
        channel(tmp_path, "release", "w") as gate,
        channel(tmp_path, "launch", "w") as launch,
        ExitStack() as stack,
    ):
        holder = stack.enter_context(
            running(
                tmp_path, 'step daemon ending bash "$FIXTURE/unit.sh"\n' + held
            )
        )
        assert received(events) == "held"
        if not owner_alive:
            release(gate)
            assert holder.wait(timeout=5) == 0
            holder = stack.enter_context(running(tmp_path, held))
            assert received(events) == "held"
        release(launch)
        blocked = received(events)
        assert f"pid {holder.pid}" in blocked
        assert "/run.lock" in blocked
        release(gate)
        assert received(events) == "acquired"
        assert holder.wait(timeout=5) == 0


def test_nested_checkers_can_nest_again(tmp_path: Path) -> None:
    _ = (tmp_path / "child.sh").write_text(
        PRELUDE
        + "if (( $1 > 0 )); then\n"
        + '    step "nested-$1" ending bash "$FIXTURE/child.sh" "$(($1 - 1))"\n'
        + '    exit "${#failed[@]}"\n'
        + "fi\n"
        + "echo acquired\n"
    )
    with running(
        tmp_path,
        'step nested ending bash "$FIXTURE/child.sh" 2\nexit "${#failed[@]}"\n',
    ) as run:
        assert run.wait(timeout=5) == 0
    assert (tmp_path / "logs/nested-1.log").read_text() == "acquired\n"
