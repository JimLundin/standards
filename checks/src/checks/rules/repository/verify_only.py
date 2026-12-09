from re import Pattern
from re import compile as regex
from typing import Final, final
lazy from collections.abc import Mapping, Sequence

from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.records import record

from checks.base.schema import Malformed
lazy from checks.rules.repository.run_steps import Job, StepFile

RULE: Final = "workflows/verify-only"
SKIPPED: Final = "workflows/skipped-check"
MERGE_GROUP: Final = "merge_group"
RUN: Final = regex(r"\bchecks run\b")
VERIFY: Final = regex(r"\bchecks verify\b")
CONDITION: Final = regex(
    r"github\.event_name\s*(?P<sign>==|!=)\s*'(?P<event>[^']*)'"
)
FIX: Final = (
    "fix: run `checks run` locally and push its passes, and have CI run only"
    " `checks verify`"
)
PLACEHOLDER: Final = (
    "fix: put the pull request's placeholder in a workflow that triggers only"
    " on `pull_request`"
)


def events(file: StepFile) -> FrozenList[str]:
    on = file.get("on", ())
    if isinstance(on, str):
        return FrozenList((on,))
    return FrozenList(on)


def allowed(job: Job, *, every: Sequence[str]) -> FrozenList[str]:
    condition = job.get("if")
    if condition is False:
        return FrozenList()
    found = FrozenList(
        (match.group("sign"), match.group("event"))
        for match in CONDITION.finditer(str(condition))
    )
    wanted = FrozenList(event for sign, event in found if sign == "==")
    excluded = FrozenList(event for sign, event in found if sign == "!=")
    return FrozenList(
        event
        for event in every
        if (event in wanted or not wanted) and event not in excluded
    )


def runs(job: Job, *, command: Pattern[str]) -> bool:
    return any(
        command.search(run)
        for step in job.get("steps", ())
        if (run := step.get("run"))
    )


def ran(path: str, *, file: StepFile) -> FrozenList[str]:
    return FrozenList(
        (
            f"{path}: job `{name}` runs `checks run`, so CI runs the checks"
            f" [{RULE}]; {FIX}, or, if it can't apply, a `{RULE}` exception"
            " with its reason"
        )
        for name, job in file.get("jobs", FrozenOrderedDict[str, Job]()).items()
        if runs(job, command=RUN)
    )


def placeholders(path: str, *, file: StepFile) -> FrozenList[str]:
    every = events(file)
    jobs = file.get("jobs", FrozenOrderedDict[str, Job]())
    checks = FrozenList(
        f"{job.get('name', name)} / "
        for name, job in jobs.items()
        if runs(job, command=VERIFY)
    )
    return FrozenList(
        skipped(path, job=name, title=title)
        for name, job in jobs.items()
        if (title := job.get("name", "")).startswith(checks)
        and is_placeholder(job, every=every)
    )


def is_placeholder(job: Job, *, every: Sequence[str]) -> bool:
    return (
        MERGE_GROUP in every
        and not runs(job, command=VERIFY)
        and MERGE_GROUP not in allowed(job, every=every)
    )


def skipped(path: str, *, job: str, title: str) -> str:
    return (
        f"{path}: job `{job}` reports `{title}` but skips `merge_group`, so"
        f" the merge queue counts the skipped check as passed [{SKIPPED}];"
        f" {PLACEHOLDER}, or, if it can't apply, a `{SKIPPED}` exception with"
        " its reason"
    )


@final
@record
class StepFinding:
    rule: str
    path: str
    line: str


def findings(
    files: Mapping[str, StepFile | Malformed],
) -> FrozenList[StepFinding]:
    parsed = FrozenOrderedDict(
        (path, file)
        for path, file in files.items()
        if not isinstance(file, Malformed)
    )
    return FrozenList((
        *(
            StepFinding(rule=RULE, path=path, line=found)
            for path, file in parsed.items()
            for found in ran(path, file=file)
        ),
        *(
            StepFinding(rule=SKIPPED, path=path, line=found)
            for path, file in parsed.items()
            for found in placeholders(path, file=file)
        ),
    ))
