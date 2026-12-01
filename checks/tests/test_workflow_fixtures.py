lazy from collections.abc import Mapping
lazy from pathlib import Path

from ordered import FrozenList, FrozenOrderedDict

from tests.helpers import entry
from tests.test_lib import outcome, python_run, write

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
      - run: import os
        shell: python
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
UVX_ON_THE_MACHINE = (
    '#!/bin/sh\nexec "$(PATH=${PATH#*:} command -v uvx)" "$@"\n'
)
MACHINE_TOOL = "#!/bin/sh\necho '<stdin>:1:1: from the machine'\nexit 1\n"


def verdicts(
    tmp_path: Path, projects: Mapping[str, Mapping[str, str]]
) -> FrozenOrderedDict[str, FrozenList[str]]:
    write(
        tmp_path,
        {
            "bin/uvx": UVX_ON_THE_MACHINE,
            "bin/shellcheck": MACHINE_TOOL,
            "bin/pyflakes": MACHINE_TOOL,
        },
    )
    for tool in ("uvx", "shellcheck", "pyflakes"):
        (tmp_path / "bin" / tool).chmod(0o755)
    return FrozenOrderedDict(
        (
            checkout,
            outcome(
                python_run(
                    tmp_path,
                    {"app.py": "", **files},
                    {},
                    checkout,
                    ("commit", "--no-cache", "--checks=workflows"),
                ),
                "workflows",
            ),
        )
        for checkout, files in projects.items()
    )


def test_the_pinned_tools_check_workflows_whatever_the_machine_has(
    tmp_path: Path,
) -> None:
    workflow = ".github/workflows/ci.yml"
    assert verdicts(
        tmp_path,
        {
            "job": {workflow: RUNNER_IN_JOB_ENV},
            "step": {workflow: RUNNER_IN_STEP_ENV},
            "relaxed": {
                workflow: RUNNER_IN_JOB_ENV,
                ".github/actionlint.yaml": IGNORING_EVERY_ERROR,
            },
            "unquoted": {workflow: UNQUOTED},
            "excepted": {
                workflow: UNQUOTED,
                "exceptions.toml": entry(
                    workflow, "workflows/shellcheck/SC2086"
                ),
            },
        },
    ) == {
        "job": ("FAIL Found 1 issues",),
        "step": ("ok All checks passed",),
        "relaxed": ("FAIL Found 1 issues",),
        "unquoted": ("FAIL Found 1 issues",),
        "excepted": ("ok All checks passed",),
    }
