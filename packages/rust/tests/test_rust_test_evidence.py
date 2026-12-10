from json import dumps
from typing import Final
lazy from collections.abc import Mapping, Sequence

import pytest
from checks.base.values import Finding, Outcome, required
from standards_runtime.collections import FrozenList
from standards_testkit.helpers import entry, excepted, ok

from standards_rust.rules.rust_test_evidence import NextestRun, mutation_run
from tests.texts import flaky_run, mutants_run, nextest_run


def flaky(texts: Mapping[str, str], *listed: tuple[str, str]) -> Outcome:
    listings = {glob: required(texts, key=path) for glob, path in listed}
    return flaky_run(
        required(texts, key="junit.xml"), listings, excepted(texts)
    )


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
        findings=FrozenList((
            Finding(rule="nextest:failure", message="app fails: boom"),
            Finding(rule="nextest:error", message="app errs: abort"),
            Finding(rule="nextest:failure", message="app bare: "),
        ))
    )


@pytest.mark.parametrize("retried", ["flakyFailure", "flakyError"])
def test_a_flaky_first_outcome_marks_the_run_flaky(retried: str) -> None:
    assert nextest_run(junit(case("retried", retried))) == NextestRun(
        findings=FrozenList((
            Finding(rule="nextest:flaky", message="app retried: "),
        )),
        flaky=True,
    )


def test_a_run_without_a_report_found_nothing() -> None:
    assert NextestRun() == NextestRun(findings=FrozenList(), flaky=False)
    assert nextest_run(junit(case("passes"))) == NextestRun()


def mutated(texts: Mapping[str, str]) -> Outcome:
    ran = mutants_run(
        required(texts, key="mutants.json"),
        texts.get("outcomes.json"),
        texts.get("eligible.json"),
    )
    return ok(mutation_run(ran, exceptions=excepted(texts)))


def test_nextest_checks_exceptions_against_the_tool_filter() -> None:
    entries = entry("cases::{first,second}", rule="flaky") + entry(
        "old_*", rule="flaky"
    )
    texts = {
        "exceptions.toml": entries,
        "junit.xml": junit(case("cases::first", "flakyFailure")),
        "matches.json": dumps({
            "rust-suites": {
                "app": {
                    "status": "listed",
                    "testcases": {
                        "cases::first": {"filter-match": {"status": "matches"}}
                    },
                }
            }
        }),
        "empty.json": dumps({"rust-suites": {}}),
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
    passed = texts | {"junit.xml": junit(case("cases::first"))}
    assert flaky(passed, ("cases::{first,second}", "matches.json")).status == 1
    failed = texts | {"junit.xml": junit(case("cases::first", "failure"))}
    assert flaky(failed, ("cases::{first,second}", "matches.json")).status == 0


def test_nextest_does_not_use_a_skipped_suite_as_evidence() -> None:
    texts = {
        "exceptions.toml": entry("old_*", rule="flaky"),
        "junit.xml": junit(),
        "report.json": dumps({
            "rust-suites": {"app": {"status": "skipped", "testcases": {}}}
        }),
    }
    assert flaky(texts, ("old_*", "report.json")).status == 0


def mutation_report(file: str, name: str, summary: str) -> Mapping[str, object]:
    return {
        "scenario": {"Mutant": {"file": file, "name": name, "package": "app"}},
        "summary": summary,
    }


def test_mutation_findings_keep_overlapping_exceptions_live() -> None:
    entries = (
        entry("src/**", rule="mutation")
        + entry("src/core.rs", rule="mutation")
        + entry("src/other.rs", rule="mutation")
    )
    texts = {
        "exceptions.toml": entries,
        "mutants.json": dumps([
            {"file": "src/core.rs", "name": "mutant", "package": "app"}
        ]),
        "outcomes.json": dumps({
            "outcomes": [
                mutation_report("src/core.rs", "mutant", "MissedMutant")
            ]
        }),
    }
    outcome = mutated(texts)
    first, summary = outcome.lines
    assert "exceptions.toml (src/other.rs, mutation)" in first
    assert summary == "Found 1 issues"
    caught = texts | {
        "outcomes.json": dumps({
            "outcomes": [
                mutation_report("src/core.rs", "mutant", "CaughtMutant")
            ]
        })
    }
    assert next(reversed(mutated(caught).lines)) == "Found 3 issues"
    unexcepted = {
        path: text for path, text in caught.items() if path != "exceptions.toml"
    }
    assert mutated(unexcepted).status == 0


def test_a_missed_mutant_without_an_exception_is_a_finding() -> None:
    texts = {
        "mutants.json": dumps([
            {"file": "src/core.rs", "name": "missed", "package": "app"},
            {
                "file": "src/core.rs",
                "package": "app",
                "name": "slow",
                "span": {"start": {"line": 7, "column": 5}},
            },
            {"file": "src/core.rs", "name": "caught", "package": "app"},
        ]),
        "outcomes.json": dumps({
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
        Finding(
            rule="cargo-mutants:missed", message="missed", path="src/core.rs"
        ),
    )
    assert outcome.status == 1
    first, *_ = outcome.lines
    assert first == (
        "app: kill score 66% (2 of 3 counted mutants killed) is below 80%"
    )


def test_a_package_at_the_score_passes_and_lists_its_survivors() -> None:
    summaries = {
        "missed": "MissedMutant",
        **dict.fromkeys(("a", "b", "c", "d"), "CaughtMutant"),
        "unviable": "Unviable",
    }
    texts = {
        "mutants.json": dumps([
            {"file": "src/core.rs", "name": name, "package": "app"}
            for name in summaries
        ]),
        "outcomes.json": dumps({
            "outcomes": [
                mutation_report("src/core.rs", name, summary)
                for name, summary in summaries.items()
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
    summaries = {
        "missed": "MissedMutant",
        **dict.fromkeys(("a", "b", "c", "d"), "CaughtMutant"),
    }
    texts = {
        "exceptions.toml": entry("src/core.rs", rule="mutation"),
        "mutants.json": dumps([
            {"file": "src/core.rs", "name": name, "package": "app"}
            for name in summaries
        ]),
        "outcomes.json": dumps({
            "outcomes": [
                mutation_report("src/core.rs", name, summary)
                for name, summary in summaries.items()
            ]
        }),
    }
    outcome = mutated(texts)
    assert outcome.status == 1
    stale, _ = outcome.lines
    assert "exceptions.toml (src/core.rs, mutation)" in stale


def test_mutation_distinguishes_no_mutants_from_an_incomplete_report() -> None:
    texts = {
        "exceptions.toml": entry("src/lib.rs", rule="mutation"),
        "mutants.json": "[]",
    }
    outcome = mutated(texts)
    first, summary = outcome.lines
    assert "exceptions.toml (src/lib.rs, mutation)" in first
    assert summary == "Found 1 issues"
    listed = texts | {
        "mutants.json": dumps([
            {"file": "src/lib.rs", "name": "mutant", "package": "app"}
        ])
    }
    incomplete = mutated(listed)
    assert incomplete.status == 1
    assert all("exceptions.toml" not in line for line in incomplete.lines)


def test_nextest_does_not_use_unrun_matching_tests_as_evidence() -> None:
    texts = {
        "exceptions.toml": entry("cases::*", rule="flaky"),
        "junit.xml": junit(case("cases::first")),
        "report.json": dumps({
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
        "exceptions.toml": entry("src/*.rs", rule="mutation"),
        "mutants.json": "[]",
        "eligible.json": dumps([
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
        "mutants.json": dumps([
            {"file": "src/lib.rs", "name": "mutant", "package": "app"}
        ]),
        "outcomes.json": dumps({"outcomes": outcomes}),
    }
    assert mutated(texts).lines == (
        "cargo-mutants did not report a complete mutation run; fix: review the tool log",
        "Found 1 issues",
    )
    complete = [{"scenario": "Baseline", "summary": "Success"}, CAUGHT]
    finished = texts | {"outcomes.json": dumps({"outcomes": complete})}
    assert mutated(finished).lines == (
        "app: kill score 100% (1 of 1 counted mutants killed) passes",
        "All checks passed",
    )


def test_a_mutation_exception_without_a_slash_matches_any_path_part() -> None:
    texts = {
        "exceptions.toml": entry("core.rs", rule="mutation"),
        "mutants.json": dumps([
            {"file": "src/core.rs", "name": "mutant", "package": "app"}
        ]),
        "outcomes.json": dumps({
            "outcomes": [
                mutation_report("src/core.rs", "mutant", "MissedMutant")
            ]
        }),
    }
    assert mutated(texts).status == 0
    unmatched = texts | {"exceptions.toml": entry("lib.rs", rule="mutation")}
    assert next(reversed(mutated(unmatched).lines)) == "Found 2 issues"


def test_a_passed_test_with_output_is_evidence() -> None:
    texts = {
        "exceptions.toml": entry("cases::first", rule="flaky"),
        "junit.xml": junit(case("cases::first", "system-out")),
        "report.json": dumps({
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
