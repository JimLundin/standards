import re
lazy from collections.abc import Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.base.schema import Malformed
from checks.rules.repository.run_steps import Job, StepFile, Trigger

RULE = "workflows/gate-once"
SKIPPED = "workflows/skipped-check"
MERGE_GROUP = "merge_group"
GATE = ".github/workflows/gate.yml"
COMMAND = re.compile(r"\bchecks gate\b")
CONDITION = re.compile(
    r"github\.event_name\s*(?P<sign>==|!=)\s*'(?P<event>[^']*)'"
)
QUEUE = "push to queue/**"
CHANGES = FrozenOrderedSet(("pull_request", MERGE_GROUP))
GATED = FrozenList((*CHANGES, QUEUE))
FIX = (
    "fix: gate only in the merge queue, on `merge_group`, and report the"
    " required check on `pull_request` from a job that does not gate"
)
PLACEHOLDER = (
    "fix: put the pull request's placeholder in a workflow that triggers only"
    " on `pull_request`"
)

type Kinds = FrozenOrderedSet[str]
type Events = FrozenOrderedDict[str, Kinds]


def listed(value: str | Sequence[str] | None) -> FrozenList[str]:
    if isinstance(value, str):
        return FrozenList((value,))
    return FrozenList(value or ())


type Given = Trigger | Sequence[Mapping[str, str]] | None


def triggers(file: StepFile) -> FrozenOrderedDict[str, Given]:
    on = file.get("on", ())
    if isinstance(on, str | Sequence):
        return FrozenOrderedDict((event, None) for event in listed(on))
    return FrozenOrderedDict(on)


def kinds_of(event: str, given: Given, named: Mapping[str, Kinds]) -> Kinds:
    if event in CHANGES:
        return FrozenOrderedSet((event,))
    if given is None or isinstance(given, Sequence):
        return FrozenOrderedSet()
    if event == "push" and any(
        branch.startswith("queue/") for branch in listed(given.get("branches"))
    ):
        return FrozenOrderedSet((QUEUE,))
    if event == "workflow_run":
        return FrozenOrderedSet(
            kind
            for name in listed(given.get("workflows"))
            for kind in named.get(name, ())
        )
    return FrozenOrderedSet()


def events(file: StepFile, named: Mapping[str, Kinds]) -> Events:
    return FrozenOrderedDict(
        (event, kinds_of(event, trigger, named))
        for event, trigger in triggers(file).items()
    )


def flattened(every: Events) -> Kinds:
    return FrozenOrderedSet(kind for kinds in every.values() for kind in kinds)


def allowed(job: Job, every: Events) -> Events:
    condition = job.get("if")
    if condition is False:
        return FrozenOrderedDict()
    found = FrozenList(
        (match.group("sign"), match.group("event"))
        for match in CONDITION.finditer(str(condition))
    )
    wanted = FrozenOrderedSet(event for sign, event in found if sign == "==")
    excluded = FrozenOrderedSet(event for sign, event in found if sign == "!=")
    return FrozenOrderedDict(
        (event, kinds)
        for event, kinds in every.items()
        if (event in wanted or not wanted) and event not in excluded
    )


def gates(job: Job) -> bool:
    match job:
        case {"uses": uses}:
            path, _, _ = uses.partition("@")
            return path.endswith(GATE)
        case _:
            return any(
                COMMAND.search(run)
                for step in job.get("steps", ())
                if (run := step.get("run"))
            )


def gated(
    file: StepFile, named: Mapping[str, Kinds]
) -> FrozenList[tuple[str, Kinds]]:
    every = events(file, named)
    return FrozenList(
        (name, kinds)
        for name, job in file.get("jobs", {}).items()
        if gates(job) and (kinds := flattened(allowed(job, every)))
    )


def reported(path: str, job: str, kinds: Kinds, every: Kinds) -> str:
    return (
        f"{path}: job `{job}` runs the gate on {', '.join(kinds)}, so the"
        f" workflows gate one change on each of {', '.join(every)} [{RULE}];"
        f" {FIX}, or, if it can't apply, a `{RULE}` exception with its reason"
    )


def placeholders(path: str, file: StepFile) -> FrozenList[str]:
    every = events(file, {})
    jobs = file.get("jobs", {})
    checks = tuple(
        f"{job.get('name', name)} / "
        for name, job in jobs.items()
        if gates(job)
    )
    return FrozenList(
        skipped(path, name, title)
        for name, job in jobs.items()
        if MERGE_GROUP in every
        and not gates(job)
        and (title := job.get("name"))
        and title.startswith(checks)
        and MERGE_GROUP not in allowed(job, every)
    )


def skipped(path: str, job: str, title: str) -> str:
    return (
        f"{path}: job `{job}` reports `{title}` but skips `merge_group`, so"
        f" the merge queue counts the skipped check as passed [{SKIPPED}];"
        f" {PLACEHOLDER}, or, if it can't apply, a `{SKIPPED}` exception with"
        " its reason"
    )


def twice(parsed: Mapping[str, StepFile]) -> FrozenList[tuple[str, str]]:
    named = FrozenOrderedDict(
        (name, flattened(events(file, {})))
        for file in parsed.values()
        if (name := file.get("name"))
    )
    jobs = FrozenList(
        (path, name, kinds)
        for path, file in parsed.items()
        for name, kinds in gated(file, named)
    )
    every = FrozenOrderedSet(
        kind for kind in GATED if any(kind in kinds for _, _, kinds in jobs)
    )
    if len(every) <= 1:
        return FrozenList()
    return FrozenList(
        (path, reported(path, name, kinds, every)) for path, name, kinds in jobs
    )


def findings(
    files: Mapping[str, StepFile | Malformed],
) -> FrozenList[tuple[str, str, str]]:
    parsed = FrozenOrderedDict(
        (path, file)
        for path, file in files.items()
        if not isinstance(file, Malformed)
    )
    return FrozenList((
        *((RULE, path, found) for path, found in twice(parsed)),
        *(
            (SKIPPED, path, found)
            for path, file in parsed.items()
            for found in placeholders(path, file)
        ),
    ))
