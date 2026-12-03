import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Literal, TypedDict
lazy from collections.abc import Sequence

from ordered.types import FrozenList, FrozenOrderedSet

from checks.core.attribution import ANSI
from checks.core.exceptions import (
    EXCEPTIONS,
    EXCEPTIONS_FILE,
    FLAKY,
    MUTATION,
    exceptions_in,
)
from checks.core.schema import JsonValue
from checks.core.stale import stale_issues
from checks.core.values import (
    Document,
    Inputs,
    Outcome,
    Request,
    Schema,
    accepted,
    matches,
    operands,
    options,
    posix,
    required,
    summarized,
)

NEXTTEST_STATUS = re.compile(
    r"""
    ^[ ]*
    (?:
        (?P<retry>TRY[ ][0-9]+[ ])?(?:PASS|LEAK)
        | (?P<flaky>FLAKY[ ][0-9]+/[0-9]+)
    )
    [ ]+ \[[^]]*\] [ ]+
    (?:\( [ ]* [0-9]+/[0-9]+ \) [ ]+)?
    (?P<binary>\S+) [ ] (?P<test>.+)$
    """,
    re.MULTILINE | re.VERBOSE,
)
MUTATION_FINDINGS = FrozenOrderedSet(("MissedMutant", "Timeout"))


@dataclass(frozen=True, slots=True)
class FilterMatch:
    status: Literal["matches", "mismatch"]


ListedTest = TypedDict(
    "ListedTest", {"filter-match": FilterMatch}, extra_items=JsonValue
)


@dataclass(frozen=True, slots=True)
class TestSuite:
    status: str
    testcases: Mapping[str, ListedTest]


NextestList = TypedDict(
    "NextestList",
    {"rust-suites": Mapping[str, TestSuite]},
    extra_items=JsonValue,
)


NEXTEST_LIST: Schema[NextestList] = Schema("NextestList")


def flaky_request(arguments: Sequence[str], _: Inputs) -> Request:
    log, *reports = arguments
    return Request(
        FrozenList((EXCEPTIONS, log, *reports[1::2])),
        documents=FrozenList((
            EXCEPTIONS_FILE,
            *(Document(path, NEXTEST_LIST) for path in reports[1::2]),
        )),
    )


def no_retry_needed(
    report: NextestList,
    finished: FrozenOrderedSet[tuple[str, str]],
    retried: FrozenOrderedSet[tuple[str, str]],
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


def flaky_run(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    log, *reports = arguments
    rows = FrozenList(
        NEXTTEST_STATUS.finditer(ANSI.sub("", required(inputs.texts, log)))
    )
    finished = FrozenOrderedSet(
        (row.group("binary"), row.group("test")) for row in rows
    )
    retried = FrozenOrderedSet(
        (row.group("binary"), row.group("test"))
        for row in rows
        if row.group("retry") or row.group("flaky")
    )
    stale = FrozenOrderedSet(
        glob
        for glob, path in zip(reports[::2], reports[1::2], strict=True)
        if no_retry_needed(
            accepted(
                inputs.records, NEXTEST_LIST, required(inputs.texts, path)
            ),
            finished,
            retried,
        )
    )
    issues = stale_issues(
        FrozenList(
            entry
            for entry in exceptions_in(inputs).entries
            if entry.rule == FLAKY and entry.path in stale
        ),
        (),
    )
    return summarized(
        FrozenList(f"{issue.path}: {issue.message}" for issue in issues)
    )


@dataclass(frozen=True, slots=True)
class Mutant:
    file: str
    name: str


class Mutated(TypedDict, extra_items=JsonValue):
    Mutant: Mutant


@dataclass(frozen=True, slots=True)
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


@dataclass(frozen=True, slots=True)
class MutationReport:
    outcomes: Sequence[Trial]


MUTANTS: Schema[Sequence[Mutant]] = Schema("Sequence[Mutant]")
MUTATION_REPORT: Schema[MutationReport] = Schema("cargo MutationReport")


def mutation_request(arguments: Sequence[str], _inputs: Inputs) -> Request:
    mutants, outcomes, *_ = operands(arguments)
    eligible = options(arguments, "--eligible=")
    return Request(
        FrozenList((EXCEPTIONS, mutants, outcomes, *eligible)),
        documents=FrozenList((
            EXCEPTIONS_FILE,
            Document(outcomes, MUTATION_REPORT),
            *(Document(path, MUTANTS) for path in (mutants, *eligible)),
        )),
    )


def mutation_trials(
    discovered: Sequence[Mutant], report: MutationReport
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


def mutation_path_matches(path: str, glob: str) -> bool:
    return (
        matches(path, glob)
        if "/" in glob
        else any(matches(part, glob) for part in PurePosixPath(path).parts)
    )


def mutation_run(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    mutants, outcomes, *unchecked = operands(arguments)
    discovered = accepted(
        inputs.records, MUTANTS, required(inputs.texts, mutants)
    )
    report = (
        accepted(
            inputs.records, MUTATION_REPORT, required(inputs.texts, outcomes)
        )
        if outcomes in inputs.texts
        else MutationReport(())
    )
    trials = mutation_trials(discovered, report)
    if trials is None:
        return summarized(
            FrozenList((
                "cargo-mutants did not report a complete mutation run; fix: review the tool log",
            ))
        )
    eligible = next(iter(options(arguments, "--eligible=")), None)
    omitted = (
        FrozenOrderedSet(
            accepted(inputs.records, MUTANTS, required(inputs.texts, eligible))
        )
        - FrozenOrderedSet(discovered)
        if eligible is not None
        else FrozenOrderedSet()
    )
    entries = FrozenList(
        entry
        for entry in exceptions_in(inputs).entries
        if entry.rule == MUTATION
    )
    missed = FrozenList(
        (posix(item.file), item.name)
        for item, summary in trials
        if summary in MUTATION_FINDINGS
    )
    uncertain = (
        *unchecked,
        *(posix(item.file) for item in omitted),
        *(file for file, _ in missed),
    )
    issues = stale_issues(
        FrozenList(
            entry
            for entry in entries
            if not any(
                mutation_path_matches(file, entry.path) for file in uncertain
            )
        ),
        (),
    )
    return summarized(
        FrozenList((
            *(
                f"{file}: {name}; fix: add a test that catches the mutant, or a `mutation` exception with its reason"
                for file, name in missed
                if not any(
                    mutation_path_matches(file, entry.path) for entry in entries
                )
            ),
            *(f"{issue.path}: {issue.message}" for issue in issues),
        ))
    )
