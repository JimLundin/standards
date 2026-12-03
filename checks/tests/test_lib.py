import json
import os
import subprocess
import sys
from dataclasses import dataclass
from shlex import join, quote
from shutil import which
lazy from collections.abc import Mapping, Sequence
lazy from pathlib import Path

import pytest
from ordered import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.base.decoding import JsonValue, decode_json
from checks.base.shell_data import unit_records
from checks.base.values import required
from checks.gates import python, rust, typescript
from checks.plan.declaration import Context
from checks.plan.selection import Passes, Project, Selection, plan
from checks.plan.suites import SUITES as SUITES_FILE
from checks.plan.suites import load
from checks.plan.units import pins_of
from checks.plan.verification import VerificationPlan, exit_code, projected
from checks.runtime import keying, notes, stream
from checks.runtime.git import repository, worktree
from tests.helpers import STANDARDS, assert_names_the_fix, entry
from tests.test_selection import keyed
lazy from checks.base.sides import Language
lazy from checks.plan.results import Tier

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
command = ["{MISSING}", "--check"]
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


def test_typescript_passes_follow_ignored_generated_inputs(
    workspace: Workspace,
) -> None:
    node = which("node")
    pin = required(pins_of((STANDARDS / "tools.env").read_text()), "NODE")
    if (
        node is None
        or subprocess.check_output((node, "--version"), text=True).strip()
        != f"v{pin}"
    ):
        pytest.skip("the pinned Node is not installed")
    project = workspace.project
    (project / "checks.toml").unlink()
    _ = (project / ".gitignore").write_text("/generated/\n")
    generated = project / "generated"
    generated.mkdir()
    declaration = generated / "value.d.ts"
    _ = declaration.write_text("export type Value = 1\n")

    def check() -> Run:
        done = subprocess.run(
            (
                "bash",
                str(STANDARDS / "typescript/check.sh"),
                "commit",
                "--checks=exceptions",
                str(project),
            ),
            capture_output=True,
            text=True,
            check=False,
            env={
                **os.environ,
                "STANDARDS_CACHE": str(workspace.root / "cache"),
                "STANDARDS_TYPESCRIPT_GENERATED": "generated",
            },
        )
        return Run(
            done.returncode, FrozenList(done.stdout.splitlines()), done.stderr
        )

    recorded = ("ok passed (recorded)",)
    fresh = ("ok All checks passed",)
    assert outcome(check(), "exceptions") == fresh
    assert outcome(check(), "exceptions") == recorded
    _ = declaration.write_text("export type Value = 2\n")
    assert outcome(check(), "exceptions") == fresh
    _ = declaration.rename(generated / "renamed.d.ts")
    assert outcome(check(), "exceptions") == fresh
    (generated / "renamed.d.ts").unlink()
    failed = check()
    assert failed.status != 0
    assert outcome(failed, "units") == (
        "FAIL could not fingerprint generated inputs; fix: regenerate the inputs",
    )


def test_a_newly_ignored_build_file_leaves_the_listing_and_unit_key(
    workspace: Workspace,
) -> None:
    target = workspace.project / "target"
    target.mkdir()
    generated = target / "generated"
    _ = generated.write_text("first build")
    tracked = target / "tracked"
    _ = tracked.write_text("source")
    _ = git(workspace.project, "add", "target/tracked")
    assert workspace.run("commit", only_present=True).status == 0
    _ = (workspace.project / ".gitignore").write_text("target/\n")
    run = workspace.run("commit", only_present=True)
    assert outcome(run, "present") == ("ok",)
    *_, summary = run.lines
    _, _, directory = summary.rpartition("logs: ")
    listing = (Path(directory) / "listing").read_bytes()
    assert b"\ttarget/generated\0" not in listing
    assert b"\ttarget/tracked\0" in listing
    _ = generated.write_text("next build")
    again = workspace.run("commit", only_present=True)
    assert outcome(again, "present") == ("ok passed (recorded)",)


def test_verify_refuses_a_unit_without_a_recorded_pass_and_runs_nothing(
    workspace: Workspace,
) -> None:
    _ = workspace.run("commit")
    run = workspace.run("commit", "--verify")
    assert run.status == 1
    assert outcome(run, "present") == ("ok passed (recorded)",)
    (absent,) = outcome(run, "absent")
    assert absent.startswith("FAIL no recorded pass of . under ")
    *_, commit = absent.split()
    assert len(commit) == 40
    (suite,) = outcome(run, "absent-suite")
    assert suite.startswith("FAIL no recorded pass of absent-suite under ")
    assert workspace.runs() == 1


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
    run = workspace.run("commit", "--verify-plan", "--checks=present")
    assert run.status == 1
    plan = verification(run)
    assert plan.checks == ["present"]
    assert plan.suites == ["absent-suite"]


def test_verify_plan_selects_the_missing_check_and_suite(
    workspace: Workspace,
) -> None:
    assert workspace.run("commit", "--checks=present").status == 0
    run = workspace.run("commit", "--verify-plan")
    assert run.status == 1
    plan = verification(run)
    assert plan.status == "missing"
    assert plan.checks == ["absent"]
    assert plan.suites == ["absent-suite"]
    check, suite = plan.missing
    assert (check.scope, check.unit) == (".", "absent")
    assert (suite.scope, suite.unit) == ("absent-suite", "absent-suite")
    assert f"{int(check.key, 16):040x}" == check.key
    assert "no recorded pass of" in run.errors
    assert workspace.runs() == 1


@pytest.mark.parametrize("flags", [("--suite=unknown",), ("--no-cache",)])
def test_verify_plan_rejects_errors_even_when_units_are_missing(
    workspace: Workspace, flags: Sequence[str]
) -> None:
    run = workspace.run("commit", "--verify-plan", *flags)
    assert run.status == 2
    assert verification(run) == VerificationPlan(
        status="error", missing=[], checks=[], suites=[]
    )


def test_verify_plan_tells_why_recorded_passes_could_not_be_fetched(
    workspace: Workspace,
) -> None:
    missing = workspace.root / "missing.git"
    _ = git(workspace.project, "remote", "set-url", "origin", str(missing))
    run = workspace.run("commit", "--verify-plan")
    assert run.status == 2
    assert verification(run) == VerificationPlan(
        status="error", missing=[], checks=[], suites=[]
    )
    assert f"git fetch failed: fatal: '{missing}' does not" in run.errors
    assert "could not fetch recorded passes" in run.errors


def verification(run: Run) -> VerificationPlan:
    return decode_json("\n".join(run.lines), VerificationPlan)


def run_verify_action(
    workspace: Workspace, script: str
) -> tuple[subprocess.CompletedProcess[str], str]:
    verifier = workspace.root / "verify.sh"
    _ = verifier.write_text("#!/usr/bin/env bash\n" + script)
    verifier.chmod(0o755)
    output = workspace.root / "action-output"
    _ = output.write_text("")
    run = subprocess.run(
        ("bash", STANDARDS / ".github/actions/verify-tier/verify.sh"),
        cwd=workspace.project,
        env={
            **os.environ,
            "CHECK_TIER": "commit",
            "CHECK_SCRIPT": str(verifier),
            "EXPECTED_COMMIT": git(
                workspace.project, "rev-parse", "HEAD"
            ).strip(),
            "GITHUB_OUTPUT": str(output),
            "REQUIRE_PASSES": "false",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    return run, output.read_text()


@pytest.mark.parametrize(
    ("selection", "status", "output"),
    [
        (("", ""), 0, "missing=false\nchecks=\nsuites=\n"),
        (("absent", ""), 0, "missing=true\nchecks=absent\nsuites=\n"),
        (
            ("", "absent-suite"),
            0,
            "missing=true\nchecks=\nsuites=absent-suite\n",
        ),
        (("unknown", ""), 2, ""),
    ],
)
def test_verify_tier_action_uses_the_plan_from_the_gate(
    workspace: Workspace, selection: tuple[str, str], status: int, output: str
) -> None:
    checks, suites = selection
    command = join(
        workspace.command((f"--checks={checks}", f"--suites={suites}"))[:-1]
    )
    script = f"""\
echo 'select check stray-summary-text' >&2
exec {command} "$@" {quote(str(workspace.project))}
"""
    run, found = run_verify_action(workspace, script)
    assert run.returncode == status, run.stderr
    assert found == output
    assert "select check stray-summary-text" in run.stderr


@pytest.mark.parametrize(
    ("payload", "status"),
    [
        ("the verifier returned no JSON", 0),
        ('{"status":"proven","missing":[],"checks":[],"suites":[]}', 1),
        (
            '{"status":"missing","missing":[],"checks":["format"],"suites":[]}',
            1,
        ),
        ('{"status":"proven","missing":[],"checks":[]}', 0),
    ],
)
def test_verify_tier_action_rejects_malformed_plans(
    workspace: Workspace, payload: str, status: int
) -> None:
    run, output = run_verify_action(
        workspace, f"printf '%s\\n' {quote(payload)}\nexit {status}\n"
    )
    assert run.returncode == 2
    assert not output
    assert "Invalid verification plan" in run.stderr


SUITE_PAIR = """\
[[suite]]
name = "first"
command = ["sh", "-c", "echo first >>$MARKER"]
[[suite.when]]
tier = "commit"
[[suite]]
name = "second"
command = ["sh", "-c", "echo second >>$MARKER"]
[[suite.when]]
tier = "commit"
"""


def test_a_suite_selection_runs_only_its_suites(workspace: Workspace) -> None:
    _ = (workspace.project / "checks.toml").write_text(SUITE_PAIR)
    run = workspace.run("commit", "--checks=", "--suites=second")
    assert run.status == 0
    assert (workspace.root / "marker").read_text() == "second\n"


def test_one_missing_pass_can_be_recorded_and_the_whole_tier_proven(
    workspace: Workspace,
) -> None:
    _ = (workspace.project / "checks.toml").write_text(SUITE_PAIR)
    assert (
        workspace.run("commit", "--checks=present", "--suites=first").status
        == 0
    )
    run = workspace.run("commit", "--verify-plan", only_present=True)
    assert run.status == 1
    assert verification(run).suites == ["second"]
    assert workspace.run("commit", "--checks=", "--suites=second").status == 0
    verified = workspace.run("commit", "--verify-plan", only_present=True)
    assert verified.status == 0
    assert verification(verified) == VerificationPlan(
        status="proven", missing=[], checks=[], suites=[]
    )
    assert (workspace.root / "marker").read_text() == "ran\nfirst\nsecond\n"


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
command = ["true"]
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
    *_, summary = run.lines
    assert summary.startswith("tier: commit,")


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


def test_a_second_run_proceeds_while_another_runs(workspace: Workspace) -> None:
    fifo, hold = workspace.holding_fifo("hold")
    first = workspace.start_commit_in_own_group(hold)
    with fifo.open("w") as release:
        second = workspace.start_commit_in_own_group()
        _, errors = second.communicate(timeout=60)
        assert second.returncode == 0, errors
        assert "waiting" not in errors
        _ = release.write("go\n")
    assert first.wait(timeout=60) == 0
    assert workspace.runs() == 2


PYTHON_SUITE = """\
[[suite]]
name = "python"
command = ["python3", "-V"]
tools = ["PYTHON"]
[[suite.when]]
tier = "commit"
"""


PINNED_SUITE = """\
[[suite]]
name = "pinned"
command = ["sh", "-c", "echo $# $1 $NODE", "sh", "at $PYTHON"]
tools = ["PYTHON"]
[[suite.when]]
tier = "commit"
"""


def test_a_suite_runs_its_arguments_with_the_pins(workspace: Workspace) -> None:
    pins = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
    _ = (workspace.project / "checks.toml").write_text(PINNED_SUITE)
    run = workspace.run("commit", only_present=True)
    assert outcome(run, "pinned") == (
        f"ok 1 at {required(pins, 'PYTHON')} {required(pins, 'NODE')}",
    )


def test_a_suite_runs_the_pinned_python(workspace: Workspace) -> None:
    pins = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
    other = workspace.root / "bin/python3"
    other.parent.mkdir()
    _ = other.write_text("#!/bin/sh\necho Python 3.0.1\n")
    other.chmod(0o755)
    _ = (workspace.project / "checks.toml").write_text(PYTHON_SUITE)
    run = workspace.run("commit", only_present=True)
    assert outcome(run, "python") == (f"ok Python {required(pins, 'PYTHON')}",)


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
            "PATH": f"{uvx.parent}:{required(os.environ, 'PATH')}",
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


def test_vulture_glob_stays_live_while_either_side_has_a_finding(
    tmp_path: Path,
) -> None:
    path = "tests/test_a.py"
    files = {
        "src/app/a.py": "",
        path: "def _dead():\n    return 1\n",
        "exceptions.toml": entry("**/*.py", "unused"),
    }
    live = python_run(
        tmp_path,
        files,
        {},
        arguments=("commit", "--checks=unused,unused-tests"),
    )
    assert live.status == 0
    files |= {path: ""}
    stale = python_run(
        tmp_path,
        files,
        {},
        arguments=("commit", "--checks=unused,unused-tests"),
    )
    assert stale.status == 1
    *_, summary = stale.lines
    _, _, directory = summary.rpartition("logs: ")
    log = (Path(directory) / "unused.log").read_text()
    assert "exceptions.toml (**/*.py, unused): matches no finding" in log
    assert outcome(stale, "unused-tests") == ("ok 0 findings",)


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
    pin = required(
        pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8")),
        "ACTIONLINT",
    )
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
    *_, summary = run.lines
    _, _, directory = summary.rpartition("logs: ")
    logs = Path(directory)
    first_line, *_ = outcome(run, "exceptions")
    assert first_line.startswith("FAIL")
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


def test_core_reuses_the_fingerprint_of_an_unchanged_library(
    tmp_path: Path,
) -> None:
    if which("rustup") is None:
        pytest.skip("rustup isn't installed")
    target = subprocess.run(
        ("rustup", "target", "list", "--toolchain", "nightly", "--installed"),
        capture_output=True,
        text=True,
        check=False,
    )
    if "wasm32v1-none" not in target.stdout.splitlines():
        pytest.skip("the nightly wasm32v1-none target isn't installed")
    project = tmp_path / "project"
    write(
        project,
        {
            "Cargo.toml": (
                '[package]\nname = "fingerprint_fixture"\nversion = "0.1.0"\n'
                'edition = "2024"\n'
            ),
            "src/lib.rs": "#![no_std]\npub const VALUE: u32 = 1;\n",
            ".gitignore": "target/\n",
        },
    )
    _ = git(project, "init", "-q")
    command = (
        "bash",
        str(STANDARDS / "rust/check.sh"),
        "commit",
        "--no-cache",
        "--checks=core",
        str(project),
    )
    for name, should_compile in (("first", True), ("second", False)):
        logs = tmp_path / name
        logs.mkdir()
        result = subprocess.run(
            (
                "env",
                f"STANDARDS_CACHE={tmp_path / 'cache'}",
                f"TMPDIR={logs}",
                "CARGO_TERM_COLOR=never",
                *command,
            ),
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        (log,) = logs.glob("*/core.log")
        output = log.read_text()
        assert ("Checking fingerprint_fixture " in output) == should_compile, (
            output
        )


NEXTEST_CARGO = """\
#!/bin/bash
case "$*" in
*"nextest --version"*) echo "cargo-nextest ${NEXTEST_PIN}" ;;
*nextest*)
    if [[ " $* " == *" --status-level pass "* ]]; then
        echo " TRY 1 FAIL [ 24.000s] fixture test_12"
        echo " TRY 2 PASS [ 12.000s] ( 1/12) fixture test_12"
        echo " TIMEOUT-PASS [ 11.000s] ( 2/12) fixture test_11"
        echo " LEAK [ 10.000s] ( 3/12) fixture test_10"
        for seconds in 2 7 1 6 5 4 8 3 9; do
            printf '    PASS [  %s.000s] fixture test_%s\n' "$seconds" "$seconds"
        done
    fi
    echo " Summary [ 36.000s] 12 tests run: 12 passed, 0 skipped"
    echo "    PASS [  12.000s] fixture test_12"
    ;;
*metadata*) echo '{"workspace_root":".","packages":[]}' ;;
*) echo "cargo fixture" ;;
esac
"""
NEXTEST_DRIVER = """\
PATH="$ROOT/bin:$PATH"
exec bash "$STANDARDS/rust/check.sh" "$@"
"""


def test_step_lists_the_ten_slowest_nextest_tests(workspace: Workspace) -> None:
    bin_dir = workspace.root / "bin"
    bin_dir.mkdir()
    cargo = bin_dir / "cargo"
    _ = cargo.write_text(NEXTEST_CARGO)
    cargo.chmod(0o755)
    (bin_dir / "cargo-nextest").symlink_to(cargo)
    _ = (workspace.root / "driver.sh").write_text(NEXTEST_DRIVER)
    _ = (workspace.project / "checks.toml").unlink()
    pins = pins_of((STANDARDS / "tools.env").read_text())
    run = workspace.run(
        "step",
        "--checks=test",
        more=(LOCAL_TIERS, f"NEXTEST_PIN={required(pins, 'NEXTEST')}"),
    )
    assert run.status == 0, (run.lines, run.errors)
    tests = ", ".join(
        f"{seconds}.000s fixture test_{seconds}" for seconds in range(12, 2, -1)
    )
    assert outcome(run, "test") == (f"ok 12 passed; slowest tests: {tests}",)


FLAKY_CARGO = """\
#!/bin/bash
case "$*" in
*"nextest --version"*) echo "cargo-nextest ${NEXTEST_PIN}" ;;
*"nextest list"*)
    echo listed >>"$MARKER"
    echo '{"rust-suites":{"fixture":{"status":"listed","testcases":{"test_old":{"filter-match":{"status":"matches"}}}}}}'
    ;;
*"nextest run"*)
    case $TEST_RESULT in
        failed) exit 1 ;;
        flaky) echo " FLAKY 2/2 [ 0.010s] fixture test_old" ;;
        *) echo " PASS [ 0.010s] fixture test_old" ;;
    esac
    echo " Summary [ 0.010s] 1 test run: 1 passed, 0 skipped"
    ;;
*metadata*) echo '{"workspace_root":".","packages":[]}' ;;
*) echo "cargo fixture" ;;
esac
"""


def test_rust_profile_checks_flaky_exceptions_only_after_nextest_completes(
    workspace: Workspace,
) -> None:
    bin_dir = workspace.root / "bin"
    bin_dir.mkdir()
    cargo = bin_dir / "cargo"
    _ = cargo.write_text(FLAKY_CARGO)
    cargo.chmod(0o755)
    (bin_dir / "cargo-nextest").symlink_to(cargo)
    _ = (workspace.root / "driver.sh").write_text(NEXTEST_DRIVER)
    _ = (workspace.project / "checks.toml").unlink()
    _ = (workspace.project / "exceptions.toml").write_text(
        entry("test_old", "flaky")
    )
    pins = pins_of((STANDARDS / "tools.env").read_text())
    settings = (LOCAL_TIERS, f"NEXTEST_PIN={required(pins, 'NEXTEST')}")
    arguments = ("step", "--no-cache", "--checks=test")

    failed = workspace.run(*arguments, more=(*settings, "TEST_RESULT=failed"))
    assert failed.status == 1
    assert workspace.runs() == 0
    flaky = workspace.run(*arguments, more=(*settings, "TEST_RESULT=flaky"))
    assert flaky.status == 0
    assert "flaky" in next(iter(outcome(flaky, "test")))

    clean = workspace.run(*arguments, more=(*settings, "TEST_RESULT=pass"))
    assert clean.status == 1
    assert outcome(clean, "test") == ("FAIL 1 passed; Found 1 issues",)
    (workspace.project / "exceptions.toml").unlink()
    fixed = workspace.run(*arguments, more=(*settings, "TEST_RESULT=pass"))
    assert fixed.status == 0


RUST_MANIFEST = """\
[package]
name = "fixture"
version = "0.1.0"
edition = "2024"
description = "Fixture crate"
license = "MIT OR Apache-2.0"
repository = "https://github.com/JimLundin/standards"
readme = false
keywords = ["testing"]
categories = ["development-tools"]
publish = false
"""
RUST_LIBRARY = """\
#[must_use]
pub const fn answer() -> i32 {
    7
}
"""
UNWRAPPING_INTEGRATION_TEST = """\
fn parsed(value: Option<i32>) -> i32 {
    value.unwrap()
}

#[test]
fn unwrapping_helper_runs() {
    assert_eq!(parsed(Some(fixture::answer())), 7);
}
"""


def rust_run(
    tmp_path: Path, checkout: str, files: Mapping[str, str], *arguments: str
) -> Run:
    project = tmp_path / checkout
    write(project, files)
    _ = git(project, "init", "-q")
    _ = git(project, "add", "-A")
    done = subprocess.run(
        ("bash", str(STANDARDS / "rust/check.sh"), *arguments),
        cwd=project,
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "STANDARDS_CACHE": str(tmp_path / "cache")},
    )
    return Run(done.returncode, FrozenList(done.stdout.splitlines()), "")


RUST_DECISIONS_STUB = """\
#!/bin/bash
if [ "$1" = --version ]; then
    echo "rust-decisions ${RUST_DECISIONS_PIN}"
    exit 0
fi
echo measure >>"$MARKER"
printf '{"path":"%s","root":"%s","line":1,"function":"main","decisions":1}\n' "$1" "$1"
[ -z "${REWRITE:-}" ] || echo 'pub const NEW: i32 = 2;' >>"$REWRITE"
[ -z "${MEASURE_FAIL:-}" ]
"""


def rust_decision_gate(workspace: Workspace) -> str:
    bin_dir = workspace.root / "bin"
    bin_dir.mkdir()
    tool = bin_dir / "rust-decisions"
    _ = tool.write_text(RUST_DECISIONS_STUB)
    tool.chmod(0o755)
    _ = (workspace.root / "driver.sh").write_text(NEXTEST_DRIVER)
    (workspace.project / "checks.toml").unlink()
    write(
        workspace.project,
        {"Cargo.toml": RUST_MANIFEST, "src/main.rs": "fn main() {}\n"},
    )
    pins = pins_of((STANDARDS / "tools.env").read_text())
    return f"RUST_DECISIONS_PIN={required(pins, 'RUST_DECISIONS')}"


@pytest.mark.parametrize(
    "checks", ["shell,shell-share", "shell", "shell-share"]
)
def test_rust_shell_checks_share_one_measurement(
    workspace: Workspace, checks: str
) -> None:
    more = (rust_decision_gate(workspace),)
    result = workspace.run("commit", f"--checks={checks}", more=more)
    assert result.status == 0, (result.lines, result.errors)
    assert workspace.runs() == 1
    for name in checks.split(","):
        assert outcome(result, name) == ("ok shell makes 1 of 1 decisions",)


@pytest.mark.parametrize("change", ["MEASURE_FAIL=1", "REWRITE=src/main.rs"])
def test_rust_shell_checks_record_no_pass_on_failed_or_changed_measurement(
    workspace: Workspace, change: str
) -> None:
    more = (rust_decision_gate(workspace), change)
    checks = "--checks=shell,shell-share"
    result = workspace.run("commit", checks, more=more)
    assert result.status == 1, (result.lines, result.errors)
    assert not workspace.pushed()


def test_crate_cfg_test_in_tests_lets_an_unwrapping_helper_pass_lint(
    tmp_path: Path,
) -> None:
    clippy = (
        f"{(STANDARDS / 'rust/clippy.toml').read_text(encoding='utf-8')}\n"
        "allow-unwrap-in-tests = true\n"
    )
    base = {
        "Cargo.toml": RUST_MANIFEST,
        "clippy.toml": clippy,
        "src/lib.rs": RUST_LIBRARY,
    }
    flags = ("commit", "--no-cache", "--checks=exceptions,lint")
    wrapped_body = "\n".join(
        f"    {line}" if line else ""
        for line in UNWRAPPING_INTEGRATION_TEST.splitlines()
    )
    wrapped = rust_run(
        tmp_path,
        "wrapped",
        {
            **base,
            "tests/integration.rs": (
                f"#[cfg(test)]\nmod integration {{\n{wrapped_body}\n}}\n"
            ),
        },
        *flags,
    )
    assert outcome(wrapped, "exceptions") == ("FAIL Found 1 issues",)

    guarded = rust_run(
        tmp_path,
        "guarded",
        {
            **base,
            "tests/integration.rs": (
                f"#![cfg(test)]\n\n{UNWRAPPING_INTEGRATION_TEST}"
            ),
        },
        *flags,
    )
    assert guarded.status == 0, guarded.lines
    assert outcome(guarded, "exceptions") == ("ok All checks passed",)
    assert outcome(guarded, "lint") == ("ok Finished",)


MODE_DRIVER = """\
set -uo pipefail
source "$STANDARDS/lib.sh"
arguments "$@"
cd "$project" || exit 2
begin python
units --toolchain=fixture
mode_unit
finish
"""


def test_a_staged_script_mode_change_invalidates_its_pass(
    workspace: Workspace,
) -> None:
    project = workspace.project
    _ = (project / "checks.toml").unlink()
    _ = (workspace.root / "driver.sh").write_text(MODE_DRIVER, newline="\n")
    write(
        project,
        {
            "launch now": "#!/bin/sh\n",
            "lib.rs": "#![no_std]\n",
            "example.txt": "A shell script begins with\n#!/bin/sh\n",
        },
    )
    (project / "launch now").chmod(0o755)
    _ = git(project, "add", "--", "launch now", "lib.rs", "example.txt")
    write(project, {"untracked": "#!/bin/sh\n"})
    assert outcome(workspace.run("commit", "--checks=mode"), "mode") == (
        "ok All checks passed",
    )
    assert workspace.run("commit", "--checks=mode", "--verify").status == 0

    _ = git(project, "update-index", "--chmod=-x", "launch now")
    assert workspace.run("commit", "--checks=mode", "--verify").status == 1
    write(project, {"launch now": "Unstaged work\n"})
    failed = workspace.run("commit", "--checks=mode")
    assert failed.status == 1
    *_, summary = failed.lines
    _, _, directory = summary.rpartition("logs: ")
    assert (
        "git update-index --chmod=+x -- 'launch now'"
        in (Path(directory) / "mode.log").read_text()
    )
    write(project, {"exceptions.toml": entry("launch now", "mode")})
    assert workspace.run("commit", "--checks=mode").status == 0

    _ = (project / "exceptions.toml").unlink()
    write(project, {"launch now": "#!/bin/sh\n"})
    _ = git(project, "update-index", "--chmod=+x", "--", "launch now")
    assert workspace.run("commit", "--checks=mode").status == 0


def test_a_nested_gate_catches_an_unstaged_mode_drop_at_the_root(
    workspace: Workspace,
) -> None:
    _ = (workspace.root / "driver.sh").write_text(MODE_DRIVER, newline="\n")
    write(
        workspace.project,
        {"tools/run": "#!/bin/sh\n", "package/README.md": "# Package\n"},
    )
    _ = git(workspace.project, "config", "core.fileMode", "true")
    script = workspace.project / "tools/run"
    script.chmod(0o755)
    _ = git(workspace.project, "add", "--", "tools/run", "package/README.md")
    nested = Workspace(workspace.root, workspace.project / "package")
    assert nested.run("commit", "--checks=mode").status == 0
    script.chmod(0o644)
    assert nested.run("commit", "--checks=mode", "--verify").status == 1
    failed = nested.run("commit", "--checks=mode")
    assert outcome(failed, "mode") == ("FAIL Found 1 issues",)
    *_, summary = failed.lines
    _, _, directory = summary.rpartition("logs: ")
    assert "chmod +x -- tools/run" in (Path(directory) / "mode.log").read_text()
    script.chmod(0o755)
    assert nested.run("commit", "--checks=mode").status == 0

    _ = git(workspace.project, "config", "core.fileMode", "false")
    script.chmod(0o644)
    assert nested.run("commit", "--checks=mode").status == 0
    _ = git(workspace.project, "update-index", "--chmod=-x", "--", "tools/run")
    assert outcome(nested.run("commit", "--checks=mode"), "mode") == (
        "FAIL Found 1 issues",
    )


TYPESCRIPT_MEASURE_STUB = """\
#!/bin/bash
if [ "${1:-}" = "--version" ]; then
    echo "typescript-measure v${TS_MEASURE_PIN}"
    exit 0
fi
echo measure >>"$MARKER"
printf '%s\\n' \
    '{"decisions":0,"function":"main","layer":"shell","line":1,"path":"src/main.ts","root":"."}' \
    '{"entry":"runMain","layer":"shell","line":1,"path":"src/main.ts","root":"."}'
"""
TYPESCRIPT_DRIVER = """\
PATH="$ROOT/bin:$PATH"
uv() {
    case " $* " in *" -m checks typescript-layers "*) echo layers >>"$MARKER" ;; esac
    command uv "$@"
}
npx() {
    [ "$1 $2 $3" = "--no-install stryker run" ] || return 1
    echo mutation >>"$MARKER"
}
node() { echo "v$NODE_PIN"; }
export -f uv npx node
exec bash "$STANDARDS/typescript/check.sh" "$@"
"""


def test_typescript_measure_runs_once_for_measure_units_and_skips_when_recorded(
    workspace: Workspace,
) -> None:
    bin_dir = workspace.root / "bin"
    bin_dir.mkdir()
    measure_stub = bin_dir / "typescript-measure"
    _ = measure_stub.write_text(TYPESCRIPT_MEASURE_STUB)
    measure_stub.chmod(0o755)
    _ = (workspace.root / "driver.sh").write_text(TYPESCRIPT_DRIVER)
    _ = (workspace.project / "checks.toml").unlink()
    write(
        workspace.project,
        {
            ".gitignore": "node_modules/\n",
            "package.json": json.dumps({
                "name": "fixture",
                "private": True,
                "standards": {"layer": "shell"},
            }),
            "src/main.ts": "export const main = (): number => 1;\n",
        },
    )
    _ = git(workspace.project, "add", "-A")
    _ = git(workspace.project, "commit", "-q", "-m", "typescript")
    (workspace.project / "node_modules/@stryker-mutator/core").mkdir(
        parents=True
    )
    pins = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
    more = (
        f"TS_MEASURE_PIN={required(pins, 'TS_MEASURE')}",
        f"NODE_PIN={required(pins, 'NODE')}",
        LOCAL_TIERS,
    )
    units = "--checks=api,shell,shell-share,entry"
    first = workspace.run("release", f"{units},mutation", more=more)
    assert first.status == 0, (first.lines, first.errors)
    marker = workspace.root / "marker"
    calls = ["layers", "measure", "mutation"]
    assert marker.read_text().splitlines() == calls
    recorded = workspace.run("commit", units, more=more)
    assert recorded.status == 0, (recorded.lines, recorded.errors)
    assert marker.read_text().splitlines() == calls
    mutation = workspace.run(
        "release", "--no-cache", "--checks=mutation", more=more
    )
    assert mutation.status == 0, (mutation.lines, mutation.errors)
    assert marker.read_text().splitlines() == [*calls, "layers", "mutation"]


def test_passing_vitest_summary_orders_and_limits_test_durations(
    workspace: Workspace,
) -> None:
    (workspace.project / "node_modules/vitest").mkdir(parents=True)
    _ = (workspace.project / "package.json").write_text('{"private":true}')
    _ = (workspace.project / "checks.toml").unlink()
    _ = (workspace.root / "driver.sh").write_text("""\
npx() {
    for ms in 12 1 5 9 11 6 3 2 7 8 4 10; do
        echo " ✓ math.test.ts > case $ms ${ms}ms"
    done
    echo " ↓ math.test.ts > skipped 50ms"
    echo " Tests  12 passed | 1 skipped"
}
export -f npx
exec bash "$STANDARDS/typescript/check.sh" "$@"
""")
    run = workspace.run("step", "--checks=test", more=(LOCAL_TIERS,))
    tests = ", ".join(
        f"{ms}ms math.test.ts > case {ms}" for ms in range(12, 2, -1)
    )
    assert outcome(run, "test") == (
        f"ok Tests 12 passed | 1 skipped; slowest tests: {tests}",
    )


def test_typescript_format_reuses_an_upstream_workspace_pass(
    workspace: Workspace,
) -> None:
    project = workspace.project
    (project / "checks.toml").unlink()
    _ = (workspace.root / "driver.sh").write_text("""\
npm() { return 0; }
node() {
    if [ "$1" = --version ]; then
        echo "v$NODE_PIN"
        return
    fi
    [[ $1 = */node_modules/oxfmt/bin/oxfmt ]] || return 2
    shift
    printf '%s\\n' "$@" >"$MARKER"
    [ -z "${FORMAT_FAIL:-}" ] || return 1
    [ -z "${FORMAT_ADD_CONFIG:-}" ] || printf '{}\n' >.oxfmtrc.json
    [ -z "${FORMAT_REWRITE:-}" ] || echo '// rewritten during format' >>"$FORMAT_REWRITE"
    echo "All matched files use the correct format"
}
export -f node npm
exec bash "$STANDARDS/typescript/check.sh" "$@"
""")
    write(
        project,
        {
            ".gitignore": ".oxfmtrc.json\n",
            "package.json": '{"workspaces":["packages/*","packages/ui/widgets"]}',
            "packages/core/package.json": '{"name":"@fixture/core"}',
            "packages/core/index.ts": "export const upstream = 1;\n",
            "packages/ui/package.json": '{"name":"@fixture/ui"}',
            "packages/ui/index.ts": "export const leaf = 1;\n",
            "packages/ui/widgets/package.json": '{"name":"@fixture/widgets"}',
            "packages/ui/widgets/index.ts": "export const widget = 1;\n",
            "index.ts": "export const root = 1;\n",
        },
    )
    pins = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
    node = f"NODE_PIN={required(pins, 'NODE')}"
    marker = workspace.root / "marker"

    def gate(*arguments: str, more: Sequence[str] = ()) -> Run:
        return workspace.run(
            "commit", "--checks=format", *arguments, more=(node, *more)
        )

    first = gate()
    assert first.status == 0, (first.lines, first.errors)
    assert all(
        file in marker.read_text().splitlines()
        for file in (
            "index.ts",
            "packages/core/index.ts",
            "packages/ui/index.ts",
        )
    )
    _ = (project / "packages/ui/index.ts").write_text(
        "export const leaf = 2;\n"
    )
    assert gate("--affected").lines == ("packages/ui",)
    verify = gate("--verify-plan")
    assert verify.status == 1
    (missing,) = verification(verify).missing
    assert (missing.scope, missing.unit) == ("packages/ui", "format")
    assert gate(more=("FORMAT_FAIL=1",)).status == 1
    assert gate("--affected").lines == ("packages/ui",)
    assert (
        gate(
            more=(f"FORMAT_REWRITE={project / 'packages/ui/index.ts'}",)
        ).status
        == 0
    )
    assert gate("--affected").lines == ("packages/ui",)
    assert gate().status == 0
    assert tuple(
        path for path in marker.read_text().splitlines() if path.endswith(".ts")
    ) == ("packages/ui/index.ts",)
    assert gate("--verify").status == 0

    for file in ("packages/ui/.editorconfig", "packages/ui/styles.css"):
        _ = (project / file).write_text("\n")
        assert gate("--affected").lines == (
            ".",
            "packages/core",
            "packages/ui",
            "packages/ui/widgets",
        )
        assert gate().status == 0

    _ = (project / "packages/ui/index.ts").write_text(
        "export const leaf = 3;\n"
    )
    assert gate(more=("FORMAT_ADD_CONFIG=1",)).status == 0
    fallback = gate("--verify-plan")
    assert fallback.status == 1
    (missing,) = verification(fallback).missing
    assert (missing.scope, missing.unit) == (".", "format")
    assert gate().status == 0
    assert not any(
        arg.startswith("--config=") for arg in marker.read_text().splitlines()
    )
    assert gate("--verify").status == 0
    _ = (project / ".oxfmtrc.json").write_text('{"semi":false}')
    assert gate("--verify").status == 1


@pytest.mark.parametrize(
    ("unit", "rule"),
    [("lint", "unused-import"), ("slop", "slop:for-range-len")],
)
def test_a_failed_python_scanner_cannot_report_stale_exceptions(
    tmp_path: Path, unit: str, rule: str
) -> None:
    write(
        tmp_path, {"bin/uvx": "#!/bin/sh\necho 'scanner failed' >&2\nexit 2\n"}
    )
    (tmp_path / "bin/uvx").chmod(0o755)
    files = {"a.py": "", "exceptions.toml": entry("a.py", rule)}
    run = python_run(
        tmp_path, files, {}, arguments=("commit", f"--checks={unit}")
    )
    (unit_summary,) = outcome(run, unit)
    assert unit_summary.startswith("FAIL")
    *_, summary = run.lines
    _, _, directory = summary.rpartition("logs: ")
    log = (Path(directory) / f"{unit}.log").read_text()
    assert "scanner failed" in log
    assert "matches no finding" not in log


@dataclass(frozen=True, slots=True)
class Answer:
    status: int
    stdout: str

    def plan(self) -> VerificationPlan:
        return decode_json(self.stdout, VerificationPlan)


@dataclass(frozen=True, slots=True)
class Answers:
    bash: Answer
    python: Answer
    keys: FrozenOrderedDict[tuple[str, str], str]


def answers(project: Path) -> Answers:
    done = subprocess.run(
        (
            "env",
            "-u",
            "CI",
            str(STANDARDS / "python/check.sh"),
            "commit",
            "--verify-plan",
            str(project),
        ),
        capture_output=True,
        text=True,
        check=False,
    )
    _, _, logs = done.stderr.strip().rpartition("logs: ")
    keys = FrozenOrderedDict(
        keyed(unit_records(Path(logs, "units.json").read_text("utf-8")))
    )
    repo = repository(str(project))
    assert repo is not None
    pins = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
    within = Project(
        "python",
        FrozenList(),
        load(
            (project / SUITES_FILE).read_text(encoding="utf-8"),
            "python",
            FrozenList(),
            FrozenList(pins),
        ),
        Context(
            str(project), str(STANDARDS), pins, worktree(str(project)), logs
        ),
    )
    found = plan(
        Selection("commit", "verify-plan"),
        within,
        python.units(within.context),
        Passes(keys, FrozenOrderedSet(notes.lookup(repo) or ())),
    )
    answer = projected(
        FrozenList(
            result
            for unit in (*found.checks, *found.suites)
            for result in unit.results
        ),
        found.errors,
    )
    written: list[str] = []
    stream.answer(written.append, answer)
    return Answers(
        Answer(done.returncode, done.stdout),
        Answer(exit_code(answer.status), "".join(written)),
        keys,
    )


def test_the_planner_answers_verify_plan_as_the_bash_gate_does_from_its_keys(
    tmp_path: Path,
) -> None:
    clone = tmp_path / "standards"
    _ = git(STANDARDS, "clone", "-q", str(STANDARDS), str(clone))
    _ = git(clone, "remote", "remove", "origin")
    project = clone / "checks"
    repo = repository(str(project))
    assert repo is not None
    first = answers(project)
    assert first.python == first.bash
    assert first.bash.status == 1
    assert first.bash.plan().suites == ["python-slop-rules"]
    assert "workflows" not in first.bash.plan().checks
    left = FrozenOrderedSet((("lint", "."), ("suite", "python-slop-rules")))
    _ = notes.record(
        repo,
        (
            (key, f"python {check} {scope}")
            for (check, scope), key in first.keys.items()
            if (check, scope) not in left
        ),
    )
    second = answers(project)
    assert second.python == second.bash
    assert second.keys == first.keys
    assert (second.bash.plan().checks, second.bash.plan().suites) == (
        ["lint"],
        ["python-slop-rules"],
    )
    _ = notes.record(
        repo,
        (
            (key, f"python {check} {scope}")
            for (check, scope), key in first.keys.items()
            if (check, scope) in left
        ),
    )
    third = answers(project)
    assert third.python == third.bash
    assert (third.bash.status, third.bash.plan().status) == (0, "proven")


def bash_keys(
    project: Path, tier: Tier, base: str | None, language: str = "python"
) -> FrozenOrderedDict[tuple[str, str], str]:
    done = subprocess.run(
        (
            "env",
            "-u",
            "CI",
            str(STANDARDS / language / "check.sh"),
            tier,
            "--verify-plan",
            *((f"--duplication-base={base}",) if base else ()),
            str(project),
        ),
        capture_output=True,
        text=True,
        check=False,
    )
    _, _, logs = done.stderr.strip().rpartition("logs: ")
    return FrozenOrderedDict(
        keyed(unit_records(Path(logs, "units.json").read_text("utf-8")))
    )


def python_keys(
    project: Path, tier: Tier, base: str | None, logs: Path
) -> FrozenOrderedDict[tuple[str, str], str]:
    pins = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
    run = keying.Run(
        python.GATE,
        Selection(tier, "verify-plan"),
        str(project),
        str(STANDARDS),
        pins,
        str(logs),
        base,
    )
    context = keying.context_of(run)
    found = keying.keyed(run, keying.declared(run, context), context)
    assert found.errors == ()
    return FrozenOrderedDict(
        (place, key)
        for place, key in found.keys.items()
        if place != ("suite", "python-slop-rules")
    )


def static(part: str, tier: Tier) -> FrozenList[tuple[str, str]]:
    release = tier == "release"
    return FrozenList(
        (check, ".")
        for check in (
            "format",
            "lint",
            "types",
            *(("test-release",) if release else ()),
            "immutability",
            "purity",
            "slop",
            "structure",
            "unused",
            "unused-tests",
            *(("imports",) if part == "checks" else ()),
            *(("mutation",) if release else ()),
        )
    )


@pytest.mark.parametrize("part", ["checks", "python/ordered"])
def test_each_unit_keys_a_part_as_the_bash_gate_does(
    tmp_path: Path, part: str
) -> None:
    clone = tmp_path / "standards"
    _ = git(STANDARDS, "clone", "-q", str(STANDARDS), str(clone))
    _ = git(clone, "remote", "remove", "origin")
    project = clone / part
    head = git(clone, "rev-parse", "HEAD").strip()
    shared = FrozenList((
        ("exceptions", "."),
        ("doc-links", "."),
        ("glossary", "."),
        ("mode", "."),
    ))
    release = python_keys(project, "release", None, tmp_path)
    assert FrozenList(release) == (
        *shared,
        *static(part, "release"),
        ("duplication", "."),
        ("volume", "."),
    )
    bash = bash_keys(project, "release", None)
    assert release.items() <= bash.items()
    assert FrozenOrderedSet(bash) - FrozenOrderedSet(release) <= (
        FrozenOrderedSet((
            ("workflows", "."),
            ("test", "."),
            ("imports", "."),
            ("suite", "python-slop-rules"),
        ))
    )
    step = python_keys(project, "step", None, tmp_path)
    assert ("test", ".") in step
    assert step.items() <= bash_keys(project, "step", None).items()
    based = python_keys(project, "commit", head, tmp_path)
    assert FrozenList(based) == (
        *shared,
        *static(part, "commit"),
        ("duplication", "."),
    )
    assert based.items() <= bash_keys(project, "commit", "HEAD").items()
    assert required(based, ("duplication", ".")) != required(
        release, ("duplication", ".")
    )


def test_each_unit_keys_the_repository_as_the_bash_gate_does(
    tmp_path: Path,
) -> None:
    clone = tmp_path / "standards"
    _ = git(STANDARDS, "clone", "-q", str(STANDARDS), str(clone))
    _ = git(clone, "remote", "remove", "origin")
    (clone / "lib.sh").chmod(0o644)
    write(clone, {".github/workflows/ci.yml": "on: push\n"})
    found = python_keys(clone, "commit", None, tmp_path)
    assert FrozenList(found)[:5] == (
        ("exceptions", "."),
        ("workflows", "."),
        ("doc-links", "."),
        ("glossary", "."),
        ("mode", "."),
    )
    assert found.items() <= bash_keys(clone, "commit", None).items()
    assert FrozenList(found)[5:] == (
        ("format", "."),
        ("lint", "."),
        ("immutability", "."),
        ("purity", "."),
        ("slop", "."),
        ("structure", "."),
        ("unused", "."),
        ("unused-tests", "."),
    )


def gate_run(argv: Sequence[str], project: Path) -> Answer:
    done = subprocess.run(
        ("env", "-u", "CI", *argv, str(project)),
        capture_output=True,
        text=True,
        check=False,
    )
    return Answer(done.returncode, done.stdout)


def bash_gate(
    project: Path,
    *arguments: str,
    tier: Tier = "commit",
    language: Language = "rust",
) -> Answer:
    return gate_run(
        (str(STANDARDS / language / "check.sh"), tier, *arguments), project
    )


def python_gate(
    project: Path,
    *arguments: str,
    tier: Tier = "commit",
    language: Language = "rust",
) -> Answer:
    return gate_run(
        (sys.executable, "-m", "checks", "gate", language, tier, *arguments),
        project,
    )


def verified_unit(line: str) -> tuple[str, str | None] | None:
    match decode_json(line, dict[str, JsonValue]):
        case {
            "record": "unit",
            "unit": str() as unit,
            "key": str() | None as key,
        }:
            return unit, key
        case _:
            return None


def verified_units(answer: Answer) -> FrozenList[tuple[str, str | None]]:
    return FrozenList(
        found
        for line in answer.stdout.splitlines()
        if (found := verified_unit(line)) is not None
    )


def bash_verified_units(answer: Answer) -> FrozenList[tuple[str, str | None]]:
    return FrozenList(
        (name, key if under == "under" else None)
        for line in answer.stdout.splitlines()
        if not line.startswith("tier: ")
        for name, *_, under, key in (line.split(),)
    )


def rust_keys(
    project: Path, logs: Path, tier: Tier = "commit"
) -> FrozenOrderedDict[tuple[str, str], str]:
    pins = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
    run = keying.Run(
        rust.GATE,
        Selection(tier, "verify-plan"),
        str(project),
        str(STANDARDS),
        pins,
        str(logs),
    )
    context = keying.context_of(run)
    found = keying.keyed(run, keying.declared(run, context), context)
    assert found.errors == ()
    return found.keys


def test_the_rust_gate_keys_and_verifies_a_part_as_the_bash_gate_does(
    tmp_path: Path,
) -> None:
    clone = tmp_path / "standards"
    _ = git(STANDARDS, "clone", "-q", str(STANDARDS), str(clone))
    _ = git(clone, "remote", "remove", "origin")
    project = clone / "rust/measure"
    keys = rust_keys(project, tmp_path)
    assert FrozenList(keys) == (
        ("exceptions", "."),
        ("doc-links", "."),
        ("glossary", "."),
        ("mode", "."),
        ("format", "."),
        ("lint", "rust-decisions"),
        ("shell", "rust-decisions"),
        ("shell-share", "."),
    )
    assert keys.items() <= bash_keys(project, "commit", None, "rust").items()
    first = python_gate(project, "--verify-plan")
    assert first == bash_gate(project, "--verify-plan")
    assert (first.status, first.plan().checks) == (
        1,
        [
            "doc-links",
            "exceptions",
            "format",
            "glossary",
            "lint",
            "mode",
            "shell",
            "shell-share",
        ],
    )
    ran = python_gate(project, "--checks=exceptions,doc-links,glossary")
    assert ran.status == 0
    assert bash_gate(project, "--checks=mode,format").status == 0
    second = python_gate(project, "--verify-plan")
    assert second == bash_gate(project, "--verify-plan")
    assert second.plan().checks == ["lint", "shell", "shell-share"]
    repo = repository(str(project))
    assert repo is not None
    _ = notes.record(
        repo,
        (
            (required(keys, (check, scope)), f"rust {check} {scope}")
            for check, scope in (
                ("lint", "rust-decisions"),
                ("shell", "rust-decisions"),
                ("shell-share", "."),
            )
        ),
    )
    third = python_gate(project, "--verify-plan")
    assert third == bash_gate(project, "--verify-plan")
    assert (third.status, third.plan().status) == (0, "proven")


def test_the_rust_gate_keys_and_proves_the_test_units_as_the_bash_gate_does(
    tmp_path: Path,
) -> None:
    clone = tmp_path / "standards"
    _ = git(STANDARDS, "clone", "-q", str(STANDARDS), str(clone))
    _ = git(clone, "remote", "remove", "origin")
    project = clone / "rust/measure"
    step = rust_keys(project, tmp_path, "step")
    *_, last = step
    assert last == ("test", "rust-decisions")
    assert step.items() <= bash_keys(project, "step", None, "rust").items()
    release = rust_keys(project, tmp_path, "release")
    assert FrozenList(release)[-5:] == (
        ("test-release", "rust-decisions"),
        ("mutation", "."),
        ("unused-dependencies", "."),
        ("duplication", "."),
        ("volume", "."),
    )
    assert ("test", "rust-decisions") not in release
    assert (
        release.items() <= bash_keys(project, "release", None, "rust").items()
    )
    assert required(step, ("test", "rust-decisions")) != required(
        release, ("test-release", "rust-decisions")
    )
    released = python_gate(project, "--verify-plan", tier="release")
    assert released == bash_gate(project, "--verify-plan", tier="release")
    assert FrozenOrderedSet((
        "test-release",
        "mutation",
        "unused-dependencies",
        "duplication",
        "volume",
    )) <= FrozenOrderedSet(released.plan().checks)
    verified = python_gate(project, "--verify", tier="release")
    bash_verified = bash_gate(project, "--verify", tier="release")
    assert verified.status == bash_verified.status == 1
    assert verified_units(verified) == bash_verified_units(bash_verified)
    assert "test-release" in released.plan().checks
    first = python_gate(project, "--verify-plan", tier="step")
    assert first == bash_gate(project, "--verify-plan", tier="step")
    assert "test" in first.plan().checks
    repo = repository(str(project))
    assert repo is not None
    _ = notes.record(
        repo,
        (
            (key, f"rust {check} {scope}")
            for (check, scope), key in step.items()
            if check != "test"
        ),
    )
    second = python_gate(project, "--verify-plan", tier="step")
    assert second == bash_gate(project, "--verify-plan", tier="step")
    assert second.plan().checks == ["test"]
    _ = notes.record(
        repo,
        (
            (
                required(step, ("test", "rust-decisions")),
                "rust test rust-decisions",
            ),
        ),
    )
    third = python_gate(project, "--verify-plan", tier="step")
    assert third == bash_gate(project, "--verify-plan", tier="step")
    assert (third.status, third.plan().status) == (0, "proven")
    assert python_gate(project, "--verify", tier="step").status == 0
    assert bash_gate(project, "--verify", tier="step").status == 0


@pytest.mark.skipif(
    which("rust-decisions") is None, reason="rust-decisions isn't installed"
)
def test_each_rust_gate_proves_the_shell_units_the_other_ran(
    tmp_path: Path,
) -> None:
    clone = tmp_path / "standards"
    _ = git(STANDARDS, "clone", "-q", str(STANDARDS), str(clone))
    _ = git(clone, "remote", "remove", "origin")
    project = clone / "rust/measure"
    shells = ("--checks=shell,shell-share", "--verify-plan")
    assert python_gate(project, *shells).plan().checks == [
        "shell",
        "shell-share",
    ]
    assert python_gate(project, "--checks=shell").status == 0
    assert bash_gate(project, "--checks=shell-share").status == 0
    python_answer = python_gate(project, *shells)
    assert python_answer == bash_gate(project, *shells)
    assert (python_answer.status, python_answer.plan().status) == (0, "proven")


LIBRARY_WORKSPACE = FrozenOrderedDict({
    "Cargo.toml": '[workspace]\nmembers = ["core", "app"]\nresolver = "3"\n',
    "core/Cargo.toml": (
        '[package]\nname = "kernel"\nversion = "0.1.0"\nedition = "2024"\n'
    ),
    "core/src/lib.rs": "#![no_std]\n\npub const fn one() -> u8 {\n    1\n}\n",
    "app/Cargo.toml": (
        '[package]\nname = "app"\nversion = "0.1.0"\nedition = "2024"\n\n'
        '[package.metadata.standards]\nlayer = "shell"\n\n'
        '[dependencies]\nkernel = { path = "../core" }\n'
    ),
    "app/src/main.rs": "fn main() {\n    let _ = kernel::one();\n}\n",
    ".gitignore": "target\n",
})


@pytest.mark.skipif(which("cargo") is None, reason="cargo isn't installed")
def test_the_rust_gate_keys_core_and_api_of_libraries_as_the_bash_gate_does(
    tmp_path: Path,
) -> None:
    project = tmp_path / "workspace"
    for name, text in LIBRARY_WORKSPACE.items():
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        _ = (project / name).write_text(text, encoding="utf-8")
    _ = git(tmp_path, "init", "-q", str(project))
    _ = git(project, "add", "-A")
    logs = tmp_path / "logs"
    logs.mkdir()
    keys = rust_keys(project, logs)
    assert FrozenList(keys)[-7:] == (
        ("lint", "kernel"),
        ("lint", "app"),
        ("core", "kernel"),
        ("api", "kernel"),
        ("shell", "kernel"),
        ("shell", "app"),
        ("shell-share", "."),
    )
    assert keys.items() <= bash_keys(project, "commit", None, "rust").items()
    assert python_gate(project, "--verify-plan") == bash_gate(
        project, "--verify-plan"
    )


@pytest.mark.skipif(
    which("cargo-nextest") is None, reason="cargo-nextest isn't installed"
)
def test_the_rust_gate_keys_the_release_tests_of_libraries_as_the_bash_gate_does(
    tmp_path: Path,
) -> None:
    project = tmp_path / "workspace"
    for name, text in LIBRARY_WORKSPACE.items():
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        _ = (project / name).write_text(text, encoding="utf-8")
    _ = git(tmp_path, "init", "-q", str(project))
    _ = git(project, "add", "-A")
    logs = tmp_path / "logs"
    logs.mkdir()
    keys = rust_keys(project, logs, "release")
    assert FrozenList(keys)[-7:] == (
        ("test-release", "kernel"),
        ("test-release", "app"),
        ("doctest", "."),
        ("mutation", "."),
        ("unused-dependencies", "."),
        ("duplication", "."),
        ("volume", "."),
    )
    assert keys.items() <= bash_keys(project, "release", None, "rust").items()
    assert python_gate(project, "--verify-plan", tier="release") == (
        bash_gate(project, "--verify-plan", tier="release")
    )


TYPESCRIPT_UNITS = FrozenOrderedSet((
    "exceptions",
    "workflows",
    "doc-links",
    "glossary",
    "mode",
    "format",
    "lint",
    "types",
    "unused",
    "unused-tests",
    "duplication",
    "volume",
))


def pinned_node() -> None:
    node = which("node")
    pin = required(pins_of((STANDARDS / "tools.env").read_text()), "NODE")
    if (
        node is None
        or subprocess.check_output((node, "--version"), text=True).strip()
        != f"v{pin}"
    ):
        pytest.skip("the pinned Node is not installed")


def typescript_keys(
    project: Path, logs: Path, tier: Tier = "commit"
) -> FrozenOrderedDict[tuple[str, str], str]:
    pins = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
    run = keying.Run(
        typescript.GATE,
        Selection(tier, "verify-plan"),
        str(project),
        str(STANDARDS),
        pins,
        str(logs),
    )
    context = keying.context_of(run)
    found = keying.keyed(run, keying.declared(run, context), context)
    assert found.errors == ()
    return found.keys


def declared_plan(answer: Answer) -> tuple[str, JsonValue]:
    plan = decode_json(answer.stdout, dict[str, JsonValue])
    missing = plan.get("missing")
    checks = plan.get("checks")
    assert isinstance(missing, list)
    assert isinstance(checks, list)
    return (
        json.dumps(plan.get("suites")),
        [
            *(
                found
                for found in missing
                if isinstance(found, dict)
                and found.get("unit") in TYPESCRIPT_UNITS
            ),
            *(check for check in checks if check in TYPESCRIPT_UNITS),
        ],
    )


def same_plans(project: Path) -> tuple[str, JsonValue]:
    bash, python = (
        declared_plan(gate(project, "--verify-plan", language="typescript"))
        for gate in (bash_gate, python_gate)
    )
    assert bash == python
    return python


@pytest.mark.parametrize(
    "part", ["typescript", "typescript/oxlint-plugins", "typescript/measure"]
)
def test_the_typescript_gate_keys_and_verifies_a_part_as_the_bash_gate_does(
    tmp_path: Path, part: str
) -> None:
    pinned_node()
    clone = tmp_path / "standards"
    _ = git(STANDARDS, "clone", "-q", str(STANDARDS), str(clone))
    _ = git(clone, "remote", "remove", "origin")
    project = clone / part
    for tier in ("commit", "release"):
        keys = typescript_keys(project, tmp_path, tier)
        bash = bash_keys(project, tier, None, "typescript")
        assert keys.items() <= bash.items()
        assert (("volume", ".") in keys) == (tier == "release")
    keys = typescript_keys(project, tmp_path)
    scopes = (
        (("format", "."), ("format", "core"))
        if part == "typescript/measure"
        else (("format", "."),)
    )
    assert FrozenList(keys) == (
        ("exceptions", "."),
        ("doc-links", "."),
        ("glossary", "."),
        ("mode", "."),
        *scopes,
        ("lint", "."),
        *((("types", "."), ("unused", ".")) if part != "typescript" else ()),
        ("api", "."),
        ("shell", "."),
        ("shell-share", "."),
        ("entry", "."),
    )
    _ = same_plans(project)
    ran = python_gate(
        project, "--checks=doc-links,glossary", language="typescript"
    )
    assert ran.status == 0
    assert (
        bash_gate(project, "--checks=mode", language="typescript").status == 0
    )
    _ = same_plans(project)
    repo = repository(str(project))
    assert repo is not None
    _ = notes.record(
        repo,
        (
            (key, f"typescript {check} {scope}")
            for (check, scope), key in keys.items()
            if check in {"exceptions", "format", "lint", "types", "unused"}
        ),
    )
    _, missing = same_plans(project)
    assert missing == []
    checked = (
        "--checks=format,lint,types,unused"
        if part != "typescript"
        else "--checks=format,lint"
    )
    bash, python = (
        gate(project, checked, "--verify-plan", language="typescript")
        for gate in (bash_gate, python_gate)
    )
    assert bash == python
    assert python.status == 0


def test_the_typescript_gate_keys_generated_inputs_as_the_bash_gate_does(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pinned_node()
    clone = tmp_path / "standards"
    _ = git(STANDARDS, "clone", "-q", str(STANDARDS), str(clone))
    _ = git(clone, "remote", "remove", "origin")
    project = clone / "typescript/oxlint-plugins"
    generated = project / "generated"
    (generated / "nested").mkdir(parents=True)
    _ = (generated / "b.d.ts").write_text("export type B = 1\n")
    _ = (generated / "nested/a.d.ts").write_text("export type A = 1\n")
    _ = (generated / "A.d.ts").write_text("export type Z = 1\n")
    plain = typescript_keys(project, tmp_path)
    monkeypatch.setenv("STANDARDS_TYPESCRIPT_GENERATED", "generated/")
    keys = typescript_keys(project, tmp_path)
    assert (
        keys.items() <= bash_keys(project, "commit", None, "typescript").items()
    )
    assert keys != plain
