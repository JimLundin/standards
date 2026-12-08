lazy from collections.abc import Mapping

import pytest
from standards_testkit.fixes import assert_findings_name_the_fix
from standards_testkit.helpers import load

from checks.base.values import Finding
from tests.texts import workflows_run as run

STANDARDS = ".github/workflows/standards.yml"
QUEUE = ".github/workflows/queue.yml"
PULL_REQUEST = ".github/workflows/pull-request.yml"
PULL_REQUEST_GATE = """\
name: Standards
on:
  pull_request:
  push:
    branches: [main]
  workflow_dispatch:
jobs:
  pull-request:
    if: github.event_name == 'pull_request'
    uses: ./.github/workflows/gate.yml
  main:
    if: github.event_name != 'pull_request' && github.ref == 'refs/heads/main'
    uses: ./.github/workflows/gate.yml
"""
QUEUED = """\
name: Queued
on:
  push:
    branches: ["queue/**"]
jobs:
  queued:
    runs-on: ubuntu-24.04
    steps:
      - run: echo queued
"""
QUEUE_GATE = """\
name: Queue
on:
  workflow_run:
    workflows: [Queued]
    types: [completed]
  workflow_dispatch:
jobs:
  gate:
    uses: ./.github/workflows/gate.yml
"""
MERGE_GROUP_GATE = """\
name: Standards
on:
  pull_request:
  merge_group:
  push:
    branches: [main]
jobs:
  gate:
    if: ${{ github.event_name == 'merge_group' }}
    uses: lundin-labs/standards/.github/workflows/gate.yml@v1
  main:
    if: github.event_name != 'pull_request' && github.event_name != 'merge_group'
    uses: ./.github/workflows/gate.yml
"""
VERDICT = """\
  verdict:
    name: gate / verdict
    runs-on: ubuntu-24.04
    steps:
      - run: echo "The merge queue gates this pull request."
"""
SKIPPED_VERDICT = f"""\
{MERGE_GROUP_GATE}{VERDICT}    if: github.event_name == 'pull_request'
"""
PULL_REQUEST_VERDICT = f"""\
on: pull_request
jobs:
{VERDICT}"""
OTHER_JOBS = """\
  lint:
    uses: ./.github/workflows/lint.yml
  build:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v4
      - run: echo build
  empty:
    runs-on: ubuntu-24.04
  never:
    if: false
    uses: ./.github/workflows/gate.yml
"""
NAMED_GATE = """\
on: [pull_request, merge_group]
jobs:
  gate:
    name: Standards
    if: github.event_name == 'merge_group'
    uses: ./.github/workflows/gate.yml
  verdict:
    name: Standards / verdict
    if: github.event_name == 'pull_request'
    runs-on: ubuntu-24.04
    steps:
      - run: echo queued
"""
STEP_GATE = """\
on: [pull_request, merge_group]
jobs:
  gate:
    runs-on: ubuntu-24.04
    steps:
      - run: uv run python -I -m checks gate python commit .
"""


def test_a_gate_on_pull_request_and_in_the_queue_fails() -> None:
    outcome = run(
        "",
        load(None),
        {
            STANDARDS: PULL_REQUEST_GATE,
            ".github/workflows/queued.yml": QUEUED,
            QUEUE: QUEUE_GATE,
        },
    )
    assert outcome.status == 1
    assert [(found.rule, found.path) for found in outcome.findings] == [
        ("workflows/gate-once", STANDARDS),
        ("workflows/gate-once", QUEUE),
    ]
    first, _ = outcome.findings
    assert first == Finding(
        "workflows/gate-once",
        (
            "job `pull-request` runs the gate on pull_request, so the workflows"
            " gate one change on each of pull_request, push to queue/**"
            " [workflows/gate-once]; fix: gate only in the merge queue, on"
            " `merge_group`, and report the required check on `pull_request`"
            " from a job that does not gate, or, if it can't apply, a"
            " `workflows/gate-once` exception with its reason"
        ),
        STANDARDS,
    )
    assert_findings_name_the_fix(outcome)


@pytest.mark.parametrize(
    "files",
    [
        {STANDARDS: MERGE_GROUP_GATE},
        {STANDARDS: MERGE_GROUP_GATE + OTHER_JOBS},
        {STANDARDS: MERGE_GROUP_GATE, PULL_REQUEST: PULL_REQUEST_VERDICT},
        {STANDARDS: PULL_REQUEST_GATE},
        {".github/workflows/queued.yml": QUEUED, QUEUE: QUEUE_GATE},
    ],
)
def test_a_gate_on_one_kind_of_change_passes(files: Mapping[str, str]) -> None:
    assert run("", load(None), files).lines == ("All checks passed",)


def test_a_step_that_runs_the_gate_on_two_events_fails() -> None:
    (finding,) = run("", load(None), {STANDARDS: STEP_GATE}).findings
    assert finding.message.startswith(
        "job `gate` runs the gate on pull_request, merge_group,"
    )


def test_a_verdict_that_skips_the_merge_queue_fails() -> None:
    outcome = run("", load(None), {STANDARDS: SKIPPED_VERDICT})
    (finding,) = outcome.findings
    assert finding.rule == "workflows/skipped-check"
    assert finding.message == (
        "job `verdict` reports `gate / verdict` but skips `merge_group`, so"
        " the merge queue counts the skipped check as passed"
        " [workflows/skipped-check]; fix: put the pull request's placeholder"
        " in a workflow that triggers only on `pull_request`, or, if it can't"
        " apply, a `workflows/skipped-check` exception with its reason"
    )
    assert_findings_name_the_fix(outcome)


def test_a_verdict_named_after_a_named_gate_job_fails() -> None:
    (finding,) = run("", load(None), {STANDARDS: NAMED_GATE}).findings
    assert finding.message.startswith(
        "job `verdict` reports `Standards / verdict` but skips"
    )
