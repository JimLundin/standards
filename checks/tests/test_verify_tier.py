import os
import sys
from dataclasses import dataclass
from typing import TypedDict
lazy from collections.abc import Mapping, Sequence
lazy from pathlib import Path

import pytest
from ordered.types import FrozenList, FrozenOrderedDict

from checks.base.schema import valid
from checks.base.values import required
from checks.plan.declaration import Command
from checks.plan.units import pins_of
from checks.runtime.decoder import decode_yaml
from checks.runtime.git import git
from checks.runtime.process import inherited, logged
from tests.helpers import STANDARDS
from tests.test_shared import repository, write

ACTION = STANDARDS / ".github/actions/verify-tier"
UV_ANSWERING_THE_PLAN = f"""\
#!{sys.executable}
import os
import sys

with open(os.environ["CALLS"], "a", encoding="utf-8") as calls:
    calls.write(" ".join((os.environ["UV_PYTHON"], *sys.argv[1:])) + "\\n")
if "gate" in sys.argv:
    sys.stdout.write(os.environ["PLAN"])
    sys.exit(int(os.environ["STATUS"]))
verify = sys.argv.index("verify-plan")
os.execv(sys.executable, (sys.executable, "-I", "-m", "checks", *sys.argv[verify:]))
"""
KEY = "0" * 40
PROVEN = '{"status":"proven","missing":[],"checks":[],"suites":[]}\n'
MISSING = (
    '{"status":"missing","missing":['
    f'{{"scope":".","unit":"lint","key":"{KEY}"}},'
    f'{{"scope":"python","unit":"python","key":"{KEY}"}}],'
    '"checks":["lint"],"suites":["python"]}\n'
)
ERROR = '{"status":"error","missing":[],"checks":[],"suites":[]}\n'


class Step(TypedDict):
    shell: str
    run: str
    env: Mapping[str, str]


class Runs(TypedDict):
    steps: Sequence[Step]


class Action(TypedDict):
    runs: Runs


@dataclass(frozen=True, slots=True)
class Given:
    tier: str = "commit"
    commit: str | None = None
    require: bool = False


@dataclass(frozen=True, slots=True)
class Ran:
    status: int
    output: str
    log: str
    calls: FrozenList[str]


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    work = repository(tmp_path, monkeypatch)
    write(work, {"app.py": "VALUE = 1\n"})
    _ = git(str(work), "add", "-A")
    _ = git(
        str(work),
        "-c",
        "user.name=fixture",
        "-c",
        "user.email=fixture@example.com",
        "commit",
        "-q",
        "-m",
        "fixture",
    )
    write(tmp_path / "bin", {"uv": UV_ANSWERING_THE_PLAN})
    (tmp_path / "bin/uv").chmod(0o755)
    return work


def steps() -> FrozenList[Step]:
    text = (ACTION / "action.yml").read_text(encoding="utf-8")
    runs = valid(decode_yaml(text, Action)).get("runs")
    return FrozenList(runs.get("steps"))


def head(checkout: Path) -> str:
    return git(str(checkout), "rev-parse", "HEAD").stdout.strip()


def act(
    checkout: Path, plan: str, status: int, given: Given | None = None
) -> Ran:
    chosen = given or Given()
    work = checkout.parent
    output = work / "github-output"
    _ = output.write_text("", encoding="utf-8")
    inputs = {
        "${{ inputs.tier }}": chosen.tier,
        "${{ inputs.commit }}": chosen.commit or head(checkout),
        "${{ inputs.language }}": "python",
        "${{ inputs.project }}": ".",
        "${{ inputs.require-passes }}": "true" if chosen.require else "false",
    }
    ambient = inherited()
    environment = {
        **ambient,
        "PATH": f"{work / 'bin'}{os.pathsep}{ambient.get('PATH', '')}",
        "GITHUB_ACTION_PATH": str(ACTION),
        "GITHUB_OUTPUT": str(output),
        "CALLS": str(work / "calls"),
        "PLAN": plan,
        "STATUS": str(status),
    }
    log = ""
    done = 0
    for number, step in enumerate(steps()):
        assert step.get("shell") == "python"
        name = f"step-{number}"
        script = work / f"{name}.py"
        _ = script.write_text(step.get("run"), encoding="utf-8")
        settings = {
            key: required(inputs, value)
            for key, value in step.get("env").items()
        }
        done = logged(
            Command(
                FrozenList((sys.executable, str(script))),
                FrozenOrderedDict(environment | settings),
                str(checkout),
            ),
            str(work / f"{name}.log"),
        )
        log += (work / f"{name}.log").read_text(encoding="utf-8")
        if done:
            break
    calls = work / "calls"
    return Ran(
        done,
        output.read_text(encoding="utf-8"),
        log,
        FrozenList(
            calls.read_text(encoding="utf-8").splitlines()
            if calls.exists()
            else ()
        ),
    )


def test_a_proven_plan_reports_nothing_missing(checkout: Path) -> None:
    ran = act(checkout, PROVEN, 0)
    assert ran.status == 0, ran.log
    assert ran.output == "missing=false\nchecks=\nsuites=\n"


@pytest.mark.parametrize("require", [False, True])
def test_a_missing_plan_names_the_checks_and_suites_to_run(
    checkout: Path, *, require: bool
) -> None:
    ran = act(checkout, MISSING, 1, Given(require=require))
    assert ran.status == (1 if require else 0), ran.log
    assert ran.output == (
        "" if require else "missing=true\nchecks=lint\nsuites=python\n"
    )


def test_an_error_plan_ends_the_action_with_the_gate_s_status(
    checkout: Path,
) -> None:
    ran = act(checkout, ERROR, 2)
    assert ran.status == 2
    assert not ran.output


@pytest.mark.parametrize(
    ("plan", "status"),
    [
        ("the gate printed no JSON\n", 0),
        (PROVEN, 1),
        (
            '{"status":"missing","missing":[],"checks":["format"],"suites":[]}',
            1,
        ),
        ('{"status":"proven","missing":[],"checks":[]}', 0),
        (MISSING, 0),
        ("", 2),
    ],
)
def test_an_invalid_plan_fails_the_action_and_sets_no_output(
    checkout: Path, plan: str, status: int
) -> None:
    ran = act(checkout, plan, status)
    assert ran.status == 2
    assert not ran.output
    assert "::error::Invalid verification plan: verify-plan: " in ran.log


def test_the_gate_verifies_the_tier_of_the_language_in_the_project(
    checkout: Path,
) -> None:
    gate, verify = act(checkout, PROVEN, 0, Given(tier="step")).calls
    python = required(
        pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8")), "PYTHON"
    )
    project = STANDARDS / "checks"
    prefix = f"{python} run --frozen -q --project {project} python -I -m checks"
    assert gate == f"{prefix} gate python step --verify-plan ."
    assert verify == f"{prefix} verify-plan github 0"


def test_a_checkout_that_is_not_the_commit_runs_no_gate(checkout: Path) -> None:
    ran = act(checkout, PROVEN, 0, Given(commit="1" * 40))
    assert ran.status == 2
    assert f"Expected a clean checkout of {'1' * 40}" in ran.log
    assert not ran.calls


def test_a_checkout_with_changes_runs_no_gate(checkout: Path) -> None:
    write(checkout, {"untracked.py": ""})
    ran = act(checkout, PROVEN, 0)
    assert ran.status == 2
    assert f"found {head(checkout)}" in ran.log
    assert not ran.calls


def test_an_unknown_tier_runs_no_gate(checkout: Path) -> None:
    ran = act(checkout, PROVEN, 0, Given(tier="nightly"))
    assert ran.status == 1
    assert "::error::Unknown standards tier nightly" in ran.log
    assert not ran.calls
