import json
lazy from collections.abc import Mapping, Sequence

import pytest

from checks.base.values import Finding, Outcome, required
from checks.rules.rust.rust_test_evidence import mutation_run
from tests.helpers import entry, excepted
from tests.texts import flaky_run, mutants_run


def flaky(texts: Mapping[str, str], *listed: tuple[str, str]) -> Outcome:
    listings = {glob: required(texts, path) for glob, path in listed}
    return flaky_run(required(texts, "run.log"), listings, excepted(texts))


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
        "run.log": "  FLAKY 2/2 [ 0.1s] app cases::first\n",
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
    texts |= {"run.log": "  PASS [ 0.1s] app cases::first\n"}
    assert flaky(texts, ("cases::{first,second}", "matches.json")).status == 1


def test_nextest_does_not_use_a_skipped_suite_as_evidence() -> None:
    texts = {
        "exceptions.toml": entry("old_*", "flaky"),
        "run.log": "",
        "report.json": json.dumps({
            "rust-suites": {"app": {"status": "skipped", "testcases": {}}}
        }),
    }
    assert flaky(texts, ("old_*", "report.json")).status == 0


def mutation_report(file: str, name: str, summary: str) -> dict[str, object]:
    return {
        "scenario": {"Mutant": {"file": file, "name": name}},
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
        "mutants.json": json.dumps([{"file": "src/core.rs", "name": "mutant"}]),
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
            {"file": "src/core.rs", "name": "missed"},
            {
                "file": "src/core.rs",
                "name": "slow",
                "span": {"start": {"line": 7, "column": 5}},
            },
            {"file": "src/core.rs", "name": "caught"},
        ]),
        "outcomes.json": json.dumps({
            "outcomes": [
                mutation_report("src/core.rs", "missed", "MissedMutant"),
                {
                    "scenario": {
                        "Mutant": {
                            "file": "src/core.rs",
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
        Finding("cargo-mutants:timeout", "slow", "src/core.rs", 7),
    )
    assert outcome.status == 1


def test_mutation_distinguishes_no_mutants_from_an_incomplete_report() -> None:
    entries = entry("src/lib.rs", "mutation") + entry("src/main.rs", "mutation")
    texts = {"exceptions.toml": entries, "mutants.json": "[]"}
    outcome = mutated(texts, "src/main.rs")
    first, summary = outcome.lines
    assert "exceptions.toml (src/lib.rs, mutation)" in first
    assert summary == "Found 1 issues"
    texts |= {
        "mutants.json": json.dumps([{"file": "src/lib.rs", "name": "mutant"}])
    }
    outcome = mutated(texts, "src/main.rs")
    assert outcome.status == 1
    assert all("exceptions.toml" not in line for line in outcome.lines)


def test_nextest_does_not_use_unrun_matching_tests_as_evidence() -> None:
    texts = {
        "exceptions.toml": entry("cases::*", "flaky"),
        "run.log": "PASS [ 0.1s] app cases::first\n",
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
            {"file": "src/lib.rs", "name": "omitted"}
        ]),
    }
    assert mutated(texts).status == 0


def test_nextest_reads_a_coloured_log() -> None:
    texts = {
        "exceptions.toml": entry("cases::first", "flaky"),
        "run.log": "\x1b[32m  PASS\x1b[0m [ 0.1s] app cases::first\n",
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


CAUGHT = mutation_report("src/lib.rs", "mutant", "CaughtMutant")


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
        "mutants.json": json.dumps([{"file": "src/lib.rs", "name": "mutant"}]),
        "outcomes.json": json.dumps({"outcomes": outcomes}),
    }
    assert mutated(texts).lines == (
        "cargo-mutants did not report a complete mutation run; fix: review the tool log",
        "Found 1 issues",
    )
    complete = [{"scenario": "Baseline", "summary": "Success"}, CAUGHT]
    texts |= {"outcomes.json": json.dumps({"outcomes": complete})}
    assert mutated(texts).lines == ("All checks passed",)


def test_a_mutation_exception_without_a_slash_matches_any_path_part() -> None:
    texts = {
        "exceptions.toml": entry("core.rs", "mutation"),
        "mutants.json": json.dumps([{"file": "src/core.rs", "name": "mutant"}]),
        "outcomes.json": json.dumps({
            "outcomes": [
                mutation_report("src/core.rs", "mutant", "MissedMutant")
            ]
        }),
    }
    assert mutated(texts).status == 0
    texts |= {"exceptions.toml": entry("lib.rs", "mutation")}
    assert next(reversed(mutated(texts).lines)) == "Found 2 issues"
