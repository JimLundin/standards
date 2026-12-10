from collections.abc import Mapping
from dataclasses import field, replace
from pathlib import PurePosixPath
from typing import Final, Literal, TypedDict, final
lazy from collections.abc import Sequence

from checks.base.exceptions import FLAKY, MUTATION, Exceptions
from checks.base.mutation import Fate, Tally, tallied
from checks.base.schema import JsonValue, Malformed
from checks.base.stale import issue_line, stale_exceptions, stale_finding
from checks.base.values import Finding, Outcome, matches, posix, summarized
from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
    OrderedSet,
)
from standards_runtime.records import record
from standards_runtime.results import Err, Ok, Result, collected
lazy from checks.base.markup import XmlElement

FLAKY_RUNS: Final = FrozenOrderedSet(("flakyFailure", "flakyError"))
TEST_OUTCOMES: Final = FrozenOrderedDict({
    "failure": "nextest:failure",
    "error": "nextest:error",
    **FrozenOrderedDict((run, "nextest:flaky") for run in FLAKY_RUNS),
})
UNFINISHED: Final = FrozenOrderedSet(("failure", "error", "skipped"))
RETRIES: Final = FrozenOrderedSet((
    "flakyFailure",
    "flakyError",
    "rerunFailure",
    "rerunError",
))
MISSED: Final = "cargo-mutants:missed"
MUTATION_FATES: Final[FrozenOrderedDict[str, Fate]] = FrozenOrderedDict({
    "CaughtMutant": "killed",
    "Timeout": "killed",
    "MissedMutant": "survived",
})


@final
@record
class FilterMatch:
    status: Literal["matches", "mismatch"]


ListedTest: Final = TypedDict(
    "ListedTest", {"filter-match": FilterMatch}, extra_items=JsonValue
)


@final
@record
class TestSuite:
    status: str
    testcases: Mapping[str, ListedTest]


NextestList: Final = TypedDict(
    "NextestList",
    {"rust-suites": Mapping[str, TestSuite]},
    extra_items=JsonValue,
)


def no_retry_needed(
    report: NextestList,
    *,
    finished: OrderedSet[tuple[str, str]],
    retried: OrderedSet[tuple[str, str]],
) -> bool:
    suites = report.get("rust-suites")
    if any(suite.status != "listed" for suite in suites.values()):
        return False
    matched = FrozenOrderedSet(
        (binary, test)
        for binary, suite in suites.items()
        for test, details in suite.testcases.items()
        if details.get("filter-match").status == "matches"
    )
    return matched <= finished and not (matched & retried)


def junit_cases(report: XmlElement) -> FrozenList[tuple[str, XmlElement]]:
    return FrozenList(
        (suite.attribute("name"), case)
        for suite in report.children
        if suite.tag == "testsuite"
        for case in suite.children
        if case.tag == "testcase"
    )


@final
@record
class NextestRun:
    findings: FrozenList[Finding] = field(default_factory=FrozenList)
    flaky: bool = False


@final
@record
class Ended:
    outcome: XmlElement
    rule: str


def first_outcome(case: XmlElement) -> Ended | None:
    return next(
        (
            Ended(outcome=child, rule=rule)
            for child in case.children
            if (rule := TEST_OUTCOMES.get(child.tag)) is not None
        ),
        None,
    )


def case_finding(binary: str, *, case: XmlElement, ended: Ended) -> Finding:
    attributes = ended.outcome.attributes
    message = attributes.get("message", attributes.get("type", ""))
    return Finding(
        rule=ended.rule, message=f"{binary} {case.attribute('name')}: {message}"
    )


def nextest_run(report: XmlElement) -> NextestRun:
    outcomes = FrozenList(
        (binary, case, ended)
        for binary, case in junit_cases(report)
        if (ended := first_outcome(case)) is not None
    )
    return NextestRun(
        findings=FrozenList(
            case_finding(binary, case=case, ended=ended)
            for binary, case, ended in outcomes
        ),
        flaky=any(ended.outcome.tag in FLAKY_RUNS for _, _, ended in outcomes),
    )


def ran_with(case: XmlElement, *, tags: OrderedSet[str]) -> bool:
    return any(child.tag in tags for child in case.children)


def flaky_run(
    report: XmlElement,
    *,
    listings: Mapping[str, Result[NextestList, Malformed]],
    exceptions: Exceptions,
) -> Result[Outcome, Malformed]:
    listed = collected(
        listing if isinstance(listing, Err) else Ok(value=(glob, listing.value))
        for glob, listing in listings.items()
    )
    if isinstance(listed, Err):
        return listed
    cases = junit_cases(report)
    finished = FrozenOrderedSet(
        (binary, case.attribute("name"))
        for binary, case in cases
        if not ran_with(case, tags=UNFINISHED)
    )
    retried = FrozenOrderedSet(
        (binary, case.attribute("name"))
        for binary, case in cases
        if ran_with(case, tags=RETRIES)
    )
    stale = FrozenOrderedSet(
        glob
        for glob, listing in listed.value
        if no_retry_needed(listing, finished=finished, retried=retried)
    )
    issues = stale_exceptions(
        FrozenList(
            entry
            for entry in exceptions.entries
            if entry.rule == FLAKY and entry.path in stale
        )
    )
    return Ok(value=summarized(FrozenList(map(issue_line, issues))))


@final
@record
class Position:
    line: int


@final
@record
class Span:
    start: Position


@final
@record
class Mutant:
    file: str
    name: str
    package: str
    span: Span | None = None


class Mutated(TypedDict, extra_items=JsonValue):
    Mutant: Mutant


@final
@record
class Trial:
    scenario: Literal["Baseline"] | Mutated
    summary: Literal[
        "Success",
        "Failure",
        "MissedMutant",
        "CaughtMutant",
        "Timeout",
        "Unviable",
    ]


@final
@record
class MutationReport:
    outcomes: Sequence[Trial]


@final
@record
class MutantsRun:
    mutants: Result[Sequence[Mutant], Malformed]
    outcomes: Result[MutationReport, Malformed] | None = None
    eligible: Result[Sequence[Mutant], Malformed] | None = None


def mutation_trials(
    discovered: Sequence[Mutant], *, report: MutationReport
) -> FrozenList[tuple[Mutant, str]] | None:
    trials = FrozenList(
        (trial.scenario.get("Mutant"), trial.summary)
        for trial in report.outcomes
        if trial.scenario != "Baseline"
    )
    if (
        sorted((item.file, item.name) for item in discovered)
        != sorted((item.file, item.name) for item, _ in trials)
        or any(trial.summary == "Failure" for trial in report.outcomes)
        or any(
            trial.scenario == "Baseline" and trial.summary != "Success"
            for trial in report.outcomes
        )
    ):
        return None
    return trials


def mutation_path_matches(path: str, *, glob: str) -> bool:
    return (
        matches(path, glob=glob)
        if "/" in glob
        else any(matches(part, glob=glob) for part in PurePosixPath(path).parts)
    )


def mutant_finding(item: Mutant) -> Finding:
    line = item.span.start.line if item.span else None
    return Finding(
        rule=MISSED, message=item.name, path=posix(item.file), line=line
    )


def package_scores(
    trials: Sequence[tuple[Mutant, str]],
) -> FrozenOrderedDict[str, Tally]:
    packages = FrozenOrderedSet(item.package for item, _ in trials)
    return FrozenOrderedDict(
        (
            package,
            tallied(
                FrozenList(
                    fate
                    for item, summary in trials
                    if item.package == package
                    and (fate := MUTATION_FATES.get(summary))
                )
            ),
        )
        for package in packages
    )


def failing_packages(scores: Mapping[str, Tally]) -> FrozenOrderedSet[str]:
    return FrozenOrderedSet(
        package for package, tally in scores.items() if not tally.passes()
    )


def mutation_run(
    ran: MutantsRun, *, exceptions: Exceptions
) -> Result[Outcome, Malformed]:
    if isinstance(ran.mutants, Err):
        return ran.mutants
    discovered = ran.mutants.value
    report = (
        ran.outcomes
        if ran.outcomes is not None
        else Ok(value=MutationReport(outcomes=()))
    )
    if isinstance(report, Err):
        return report
    trials = mutation_trials(discovered, report=report.value)
    if trials is None:
        return Ok(
            value=summarized(
                FrozenList((
                    "cargo-mutants did not report a complete mutation run; fix: review the tool log",
                ))
            )
        )
    eligible = ran.eligible if ran.eligible is not None else Ok(value=())
    if isinstance(eligible, Err):
        return eligible
    omitted = FrozenOrderedSet(eligible.value) - FrozenOrderedSet(discovered)
    entries = FrozenList(
        entry for entry in exceptions.entries if entry.rule == MUTATION
    )
    counted = FrozenList(
        (item, summary)
        for item, summary in trials
        if not any(
            mutation_path_matches(posix(item.file), glob=entry.path)
            for entry in entries
        )
    )
    scores = package_scores(counted)
    failing = failing_packages(scores)
    unexcused = failing_packages(package_scores(trials))
    missed = FrozenList(
        item for item, summary in counted if summary == "MissedMutant"
    )
    uncertain = (
        *(posix(item.file) for item in omitted),
        *(
            posix(item.file)
            for item, summary in trials
            if summary == "MissedMutant" and item.package in unexcused
        ),
    )
    issues = stale_exceptions(
        FrozenList(
            entry
            for entry in entries
            if not any(
                mutation_path_matches(file, glob=entry.path)
                for file in uncertain
            )
        )
    )
    reported = FrozenList(
        mutant_finding(item) for item in missed if item.package in failing
    )
    outcome = summarized(
        FrozenList((
            *(
                f"{found.path}: {found.message}; fix: add a test that catches the mutant, or a `mutation` exception with its reason"
                for found in reported
            ),
            *map(issue_line, issues),
        ))
    )
    return Ok(
        value=replace(
            outcome,
            lines=FrozenList((
                *(
                    f"{package}: {tally.text()}"
                    for package, tally in scores.items()
                ),
                *(
                    f"{posix(item.file)}: {item.name}: missed"
                    for item in missed
                    if item.package not in failing
                ),
                *outcome.lines,
            )),
            findings=FrozenList((*reported, *map(stale_finding, issues))),
        )
    )
