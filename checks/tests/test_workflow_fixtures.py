import os
from typing import Final
lazy from collections.abc import Mapping
lazy from pathlib import Path

from standards_runtime.collections import FrozenOrderedDict
from standards_testkit.helpers import entry, gated
from standards_testkit.worktrees import write

from checks.base.values import required
from checks.runtime.git import git

RUNNER_IN_JOB_ENV: Final = """\
on: push
jobs:
  build:
    runs-on: ubuntu-latest
    env:
      SCRATCH: ${{ runner.temp }}/scratch
    steps:
      - run: echo "$SCRATCH"
"""
RUNNER_IN_STEP_ENV: Final = """\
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
UNQUOTED: Final = """\
on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: echo $HOME
"""
IGNORING_EVERY_ERROR: Final = """\
paths:
  .github/workflows/**/*.yml:
    ignore:
      - .+
"""
UVX_ON_THE_MACHINE: Final = (
    '#!/bin/sh\nexec "$(PATH=${PATH#*:} command -v uvx)" "$@"\n'
)
MACHINE_TOOL: Final = (
    "#!/bin/sh\necho '<stdin>:1:1: from the machine'\nexit 1\n"
)


def verdicts(
    tmp_path: Path, projects: Mapping[str, Mapping[str, str]]
) -> FrozenOrderedDict[str, tuple[str, int]]:
    write(
        tmp_path,
        files={
            "bin/uvx": UVX_ON_THE_MACHINE,
            "bin/shellcheck": MACHINE_TOOL,
            "bin/pyflakes": MACHINE_TOOL,
        },
    )
    for tool in ("uvx", "shellcheck", "pyflakes"):
        (tmp_path / "bin" / tool).chmod(0o755)
    path = f"{tmp_path / 'bin'}:{required(FrozenOrderedDict(os.environ), key='PATH')}"
    found: list[tuple[str, tuple[str, int]]] = []
    for checkout, files in projects.items():
        project = tmp_path / checkout
        write(project, files=files)
        _ = git({"PATH": path}, "init", "-q", directory=str(project))
        _ = git({"PATH": path}, "add", "-A", directory=str(project))
        run = gated(
            "python", "workflows", project=project, environment={"PATH": path}
        )
        (result,) = run.units
        issues = f"\n{run.log('workflows')}".count("\n.github/workflows/")
        found.append((checkout, (result.status, issues)))
    return FrozenOrderedDict(found)


def test_the_pinned_tools_check_workflows_whatever_the_machine_has(
    tmp_path: Path,
) -> None:
    workflow = ".github/workflows/ci.yml"
    assert verdicts(
        tmp_path,
        {
            "job": {workflow: RUNNER_IN_JOB_ENV},
            "step": {
                workflow: RUNNER_IN_STEP_ENV,
                "exceptions.toml": entry(workflow, rule="workflows/run"),
            },
            "inline": {workflow: RUNNER_IN_STEP_ENV},
            "relaxed": {
                workflow: RUNNER_IN_JOB_ENV,
                ".github/actionlint.yaml": IGNORING_EVERY_ERROR,
            },
            "unquoted": {workflow: UNQUOTED},
            "excepted": {
                workflow: UNQUOTED,
                "exceptions.toml": entry(
                    workflow, rule="workflows/shellcheck/SC2086"
                ),
            },
        },
    ) == {
        "job": ("failed", 1),
        "step": ("passed", 0),
        "inline": ("failed", 1),
        "relaxed": ("failed", 1),
        "unquoted": ("failed", 1),
        "excepted": ("passed", 0),
    }
