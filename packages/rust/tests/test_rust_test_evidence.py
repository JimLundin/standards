import json
from typing import Final
lazy from collections.abc import Mapping, Sequence

import pytest
from checks.base.values import Finding, Outcome, required
from ordered.types import FrozenList
from standards_testkit.helpers import entry, excepted

from standards_rust.rules.rust_test_evidence import NextestRun, mutation_run
from tests.texts import flaky_run, mutants_run, nextest_run


def flaky(texts: Mapping[str, str], *listed: tuple[str, str]) -> Outcome:
    listings = {glob: required(texts, path) for glob, path in listed}
    return flaky_run(required(texts, "junit.xml"), listings, excepted(texts))


def junit(*cases: str) -> str:
    return (
        '<testsuites name="nextest-run"><testsuite name="app">'
        f"{''.join(cases)}</testsuite></testsuites>"
    )


def case(name: str, *outcomes: str) -> str:
    inner = "".join(f"<{outcome}/>" for outcome in outcomes)
    return f'<testcase name="{name}">{inner}</testcase>'


def test_nextest_reports_the_first_outcome_of_each_case() -> None:
    report = junit(
        case("passes", "system-out"),
        case(
            "fails",
            "system-out",
            'failure message="boom" type="panic"',
            "flakyFailure",
        ),
        case("errs", 'error type="abort"'),
        case("bare", "failure"),
    ).replace(
        "</testsuites>",
        f'<other name="x">{case("no", "failure")}</other></testsuites>',
    )
    assert nextest_run(report) == NextestRun(
        FrozenList((
            Finding("nextest:failure", "app fails: boom"),
            Finding("nextest:error", "app errs: abort"),
            Finding("nextest:failure", "app bare: "),
        ))
    )


@pytest.mark.parametrize("retried", ["flakyFailure", "flakyError"])
def test_a_flaky_first_outcome_marks_the_run_flaky(retried: str) -> None:
    assert nextest_run(junit(case("retried", retried))) == NextestRun(
        FrozenList((Finding("nextest:flaky", "app retried: "),)), flaky=True
    )


def test_a_run_without_a_report_found_nothing() -> None:
    assert NextestRun() == NextestRun(FrozenList(), flaky=False)
    assert nextest_run(junit(case("passes"))) == NextestRun()


def mutated(texts: Mapping[str, str], *unchecked: str) -> Outcome:
    ran = mutants_run(
        required(texts, "mutants.json"),
        texts.get("outcomes.json"),
        texts.get("eligible.json"),
    )
    return mutation_run(ran, unchecked, excepted(texts))


def test_nextest_checks_exceptions_against_the_tool_filter() -> None:
    entries = entry("cases::{first,second}", "flaky") + entry("old_*", "flaky")
    texts = {
        "exceptions.toml": entries,
        "junit.xml": junit(case("cases::first", "flakyFailure")),
        "matches.json": json.dumps({
            "rust-suites": {
                "app": {
                    "status": "listed",
                    "testcases": {
                        "cases::first": {"filter-match": {"status": "matches"}}
                    },
                }
            }
        }),
        "empty.json": json.dumps({"rust-suites": {}}),
    }
    outcome = flaky(
        texts,
        ("cases::{first,second}", "matches.json"),
        ("old_*", "empty.json"),
    )
    assert outcome.status == 1
    first, summary = outcome.lines
    assert "exceptions.toml (old_*, flaky)" in first
    assert summary == "Found 1 issues"
    texts |= {"junit.xml": junit(case("cases::first"))}
    assert flaky(texts, ("cases::{first,second}", "matches.json")).status == 1
    texts |= {"junit.xml": junit(case("cases::first", "failure"))}
    assert flaky(texts, ("cases::{first,second}", "matches.json")).status == 0


def test_nextest_does_not_use_a_skipped_suite_as_evidence() -> None:
    texts = {
        "exceptions.toml": entry("old_*", "flaky"),
        "junit.xml": junit(),
        "report.json": json.dumps({
            "rust-suites": {"app": {"status": "skipped", "testcases": {}}}
        }),
    }
    assert flaky(texts, ("old_*", "report.json")).status == 0


def mutation_report(file: str, name: str, summary: str) -> dict[str, object]:
    return {
        "scenario": {"Mutant": {"file": file, "name": name, "package": "app"}},
        "summary": summary,
    }


def test_mutation_findings_keep_overlapping_exceptions_live() -> None:
    entries = (
        entry("src/**", "mutation")
        + entry("src/core.rs", "mutation")
        + entry("src/other.rs", "mutation")
    )
    texts = {
        "exceptions.toml": entries,
        "mutants.json": json.dumps([
            {"file": "src/core.rs", "name": "mutant", "package": "app"}
        ]),
        "outcomes.json": json.dumps({
            "outcomes": [
                mutation_report("src/core.rs", "mutant", "MissedMutant")
            ]
        }),
    }
    outcome = mutated(texts)
    first, summary = outcome.lines
    assert "exceptions.toml (src/other.rs, mutation)" in first
    assert summary == "Found 1 issues"
    texts |= {
        "outcomes.json": json.dumps({
            "outcomes": [
                mutation_report("src/core.rs", "mutant", "CaughtMutant")
            ]
        })
    }
    assert next(reversed(mutated(texts).lines)) == "Found 3 issues"
    _ = texts.pop("exceptions.toml")
    assert mutated(texts).status == 0


def test_a_missed_mutant_without_an_exception_is_a_finding() -> None:
    texts = {
        "mutants.json": json.dumps([
            {"file": "src/core.rs", "name": "missed", "package": "app"},
            {
                "file": "src/core.rs",
                "package": "app",
                "name": "slow",
                "span": {"start": {"line": 7, "column": 5}},
            },
            {"file": "src/core.rs", "name": "caught", "package": "app"},
        ]),
        "outcomes.json": json.dumps({
            "outcomes": [
                mutation_report("src/core.rs", "missed", "MissedMutant"),
                {
                    "scenario": {
                        "Mutant": {
                            "file": "src/core.rs",
                            "package": "app",
                            "name": "slow",
                            "span": {"start": {"line": 7, "column": 5}},
                        }
                    },
                    "summary": "Timeout",
                },
                mutation_report("src/core.rs", "caught", "CaughtMutant"),
            ]
        }),
    }
    outcome = mutated(texts)
    assert outcome.findings == (
        Finding("cargo-mutants:missed", "missed", "src/core.rs"),
    )
    assert outcome.status == 1
    first, *_ = outcome.lines
    assert first == (
        "app: kill score 66% (2 of 3 counted mutants killed) is below 80%"
    )


def test_a_package_at_the_score_passes_and_lists_its_survivors() -> None:
    names = ("missed", "a", "b", "c", "d", "unviable")
    summaries = ("MissedMutant", *("CaughtMutant",) * 4, "Unviable")
    texts = {
        "mutants.json": json.dumps([
            {"file": "src/core.rs", "name": name, "package": "app"}
            for name in names
        ]),
        "outcomes.json": json.dumps({
            "outcomes": [
                mutation_report("src/core.rs", name, summary)
                for name, summary in zip(names, summaries, strict=True)
            ]
        }),
    }
    outcome = mutated(texts)
    assert outcome.status == 0
    assert outcome.findings == ()
    assert outcome.lines == (
        "app: kill score 80% (4 of 5 counted mutants killed) passes",
        "src/core.rs: missed: missed",
        "All checks passed",
    )


def test_an_exception_is_stale_once_its_package_reaches_the_score() -> None:
    names = ("missed", "a", "b", "c", "d")
    texts = {
        "exceptions.toml": entry("src/core.rs", "mutation"),
        "mutants.json": json.dumps([
            {"file": "src/core.rs", "name": name, "package": "app"}
            for name in names
        ]),
        "outcomes.json": json.dumps({
            "outcomes": [
                mutation_report("src/core.rs", name, summary)
                for name, summary in zip(
                    names, ("MissedMutant", *("CaughtMutant",) * 4), strict=True
                )
            ]
        }),
    }
    outcome = mutated(texts)
    assert outcome.status == 1
    stale, _ = outcome.lines
    assert "exceptions.toml (src/core.rs, mutation)" in stale


def test_mutation_distinguishes_no_mutants_from_an_incomplete_report() -> None:
    entries = entry("src/lib.rs", "mutation") + entry("src/main.rs", "mutation")
    texts = {"exceptions.toml": entries, "mutants.json": "[]"}
    outcome = mutated(texts, "src/main.rs")
    first, summary = outcome.lines
    assert "exceptions.toml (src/lib.rs, mutation)" in first
    assert summary == "Found 1 issues"
    texts |= {
        "mutants.json": json.dumps([
            {"file": "src/lib.rs", "name": "mutant", "package": "app"}
        ])
    }
    outcome = mutated(texts, "src/main.rs")
    assert outcome.status == 1
    assert all("exceptions.toml" not in line for line in outcome.lines)


def test_nextest_does_not_use_unrun_matching_tests_as_evidence() -> None:
    texts = {
        "exceptions.toml": entry("cases::*", "flaky"),
        "junit.xml": junit(case("cases::first")),
        "report.json": json.dumps({
            "rust-suites": {
                "app": {
                    "status": "listed",
                    "testcases": {
                        "cases::first": {"filter-match": {"status": "matches"}},
                        "cases::other": {"filter-match": {"status": "matches"}},
                    },
                }
            }
        }),
    }
    assert flaky(texts, ("cases::*", "report.json")).status == 0


def test_mutation_ignores_path_coverage_omitted_by_the_tool_scope() -> None:
    texts = {
        "exceptions.toml": entry("src/*.rs", "mutation"),
        "mutants.json": "[]",
        "eligible.json": json.dumps([
            {"file": "src/lib.rs", "name": "omitted", "package": "app"}
        ]),
    }
    assert mutated(texts).status == 0


CAUGHT: Final = mutation_report("src/lib.rs", "mutant", "CaughtMutant")


@pytest.mark.parametrize(
    "outcomes",
    [
        [{"scenario": "Baseline", "summary": "Timeout"}, CAUGHT],
        [
            {"scenario": "Baseline", "summary": "Success"},
            mutation_report("src/lib.rs", "mutant", "Failure"),
        ],
    ],
)
def test_a_failed_trial_or_baseline_makes_the_run_incomplete(
    outcomes: Sequence[Mapping[str, object]],
) -> None:
    texts = {
        "mutants.json": json.dumps([
            {"file": "src/lib.rs", "name": "mutant", "package": "app"}
        ]),
        "outcomes.json": json.dumps({"outcomes": outcomes}),
    }
    assert mutated(texts).lines == (
        "cargo-mutants did not report a complete mutation run; fix: review the tool log",
        "Found 1 issues",
    )
    complete = [{"scenario": "Baseline", "summary": "Success"}, CAUGHT]
    texts |= {"outcomes.json": json.dumps({"outcomes": complete})}
    assert mutated(texts).lines == (
        "app: kill score 100% (1 of 1 counted mutants killed) passes",
        "All checks passed",
    )


def test_a_mutation_exception_without_a_slash_matches_any_path_part() -> None:
    texts = {
        "exceptions.toml": entry("core.rs", "mutation"),
        "mutants.json": json.dumps([
            {"file": "src/core.rs", "name": "mutant", "package": "app"}
        ]),
        "outcomes.json": json.dumps({
            "outcomes": [
                mutation_report("src/core.rs", "mutant", "MissedMutant")
            ]
        }),
    }
    assert mutated(texts).status == 0
    texts |= {"exceptions.toml": entry("lib.rs", "mutation")}
    assert next(reversed(mutated(texts).lines)) == "Found 2 issues"


def test_a_passed_test_with_output_is_evidence() -> None:
    texts = {
        "exceptions.toml": entry("cases::first", "flaky"),
        "junit.xml": junit(case("cases::first", "system-out")),
        "report.json": json.dumps({
            "rust-suites": {
                "app": {
                    "status": "listed",
                    "testcases": {
                        "cases::first": {"filter-match": {"status": "matches"}}
                    },
                }
            }
        }),
    }
    assert flaky(texts, ("cases::first", "report.json")).status == 1
