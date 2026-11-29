lazy from collections.abc import Mapping
lazy from pathlib import Path

from ordered import FrozenList, FrozenOrderedDict

from tests.helpers import entry
from tests.test_lib import outcome, python_run

RUNNER_IN_JOB_ENV = """\
on: push
jobs:
  build:
    runs-on: ubuntu-latest
    env:
      SCRATCH: ${{ runner.temp }}/scratch
    steps:
      - run: echo "$SCRATCH"
"""
RUNNER_IN_STEP_ENV = """\
on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: echo "$SCRATCH"
        env:
          SCRATCH: ${{ runner.temp }}/scratch
"""
UNQUOTED = """\
on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: echo $HOME
"""
IGNORING_EVERY_ERROR = """\
paths:
  .github/workflows/**/*.yml:
    ignore:
      - .+
"""


def verdicts(
    tmp_path: Path, projects: Mapping[str, Mapping[str, str]]
) -> FrozenOrderedDict[str, FrozenList[str]]:
    return FrozenOrderedDict(
        (
            checkout,
            outcome(
                python_run(
                    tmp_path,
                    files,
                    {},
                    checkout,
                    ("commit", "--no-cache", "--checks=workflows"),
                ),
                "workflows",
            ),
        )
        for checkout, files in projects.items()
    )


def test_the_runner_context_fails_workflows_in_a_job_env_only(
    tmp_path: Path,
) -> None:
    assert verdicts(
        tmp_path,
        {
            "job": {".github/workflows/ci.yml": RUNNER_IN_JOB_ENV},
            "step": {".github/workflows/ci.yml": RUNNER_IN_STEP_ENV},
        },
    ) == {"job": ("FAIL Found 1 issues",), "step": ("ok All checks passed",)}


def test_a_project_s_actionlint_config_relaxes_nothing(tmp_path: Path) -> None:
    workflow = {".github/workflows/ci.yml": RUNNER_IN_JOB_ENV}
    relaxed = {**workflow, ".github/actionlint.yaml": IGNORING_EVERY_ERROR}
    assert verdicts(tmp_path, {"relaxed": relaxed}) == {
        "relaxed": ("FAIL Found 1 issues",)
    }


def test_shellcheck_runs_at_its_pin_and_takes_an_exception_per_code(
    tmp_path: Path,
) -> None:
    workflow = {".github/workflows/ci.yml": UNQUOTED}
    excepted = {
        **workflow,
        "exceptions.toml": entry(
            ".github/workflows/ci.yml", "workflows/shellcheck/SC2086"
        ),
    }
    assert verdicts(tmp_path, {"plain": workflow, "excepted": excepted}) == {
        "plain": ("FAIL Found 1 issues",),
        "excepted": ("ok All checks passed",),
    }
