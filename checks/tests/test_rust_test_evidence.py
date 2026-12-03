import json

from checks.base.values import Finding
from checks.commands import run
from tests.helpers import entry, inputs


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
    outcome = run(
        (
            "rust-flaky",
            "run.log",
            "cases::{first,second}",
            "matches.json",
            "old_*",
            "empty.json",
        ),
        inputs(texts),
    )
    assert outcome.status == 1
    first, summary = outcome.lines
    assert "exceptions.toml (old_*, flaky)" in first
    assert summary == "Found 1 issues"
    texts |= {"run.log": "  PASS [ 0.1s] app cases::first\n"}
    assert (
        run(
            ("rust-flaky", "run.log", "cases::{first,second}", "matches.json"),
            inputs(texts),
        ).status
        == 1
    )


def test_nextest_does_not_use_a_skipped_suite_as_evidence() -> None:
    texts = {
        "exceptions.toml": entry("old_*", "flaky"),
        "run.log": "",
        "report.json": json.dumps({
            "rust-suites": {"app": {"status": "skipped", "testcases": {}}}
        }),
    }
    assert (
        run(
            ("rust-flaky", "run.log", "old_*", "report.json"), inputs(texts)
        ).status
        == 0
    )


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
    arguments = ("rust-mutation", "mutants.json", "outcomes.json")
    outcome = run(arguments, inputs(texts))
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
    assert (
        next(reversed(run(arguments, inputs(texts)).lines)) == "Found 3 issues"
    )
    _ = texts.pop("exceptions.toml")
    assert run(arguments, inputs(texts)).status == 0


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
    outcome = run(
        ("rust-mutation", "mutants.json", "outcomes.json"), inputs(texts)
    )
    assert outcome.findings == (
        Finding("cargo-mutants:missed", "missed", "src/core.rs"),
        Finding("cargo-mutants:timeout", "slow", "src/core.rs", 7),
    )
    assert outcome.status == 1


def test_mutation_distinguishes_no_mutants_from_an_incomplete_report() -> None:
    entries = entry("src/lib.rs", "mutation") + entry("src/main.rs", "mutation")
    texts = {"exceptions.toml": entries, "mutants.json": "[]"}
    arguments = (
        "rust-mutation",
        "mutants.json",
        "outcomes.json",
        "src/main.rs",
    )
    outcome = run(arguments, inputs(texts))
    first, summary = outcome.lines
    assert "exceptions.toml (src/lib.rs, mutation)" in first
    assert summary == "Found 1 issues"
    texts |= {
        "mutants.json": json.dumps([{"file": "src/lib.rs", "name": "mutant"}])
    }
    outcome = run(arguments, inputs(texts))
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
    arguments = ("rust-flaky", "run.log", "cases::*", "report.json")
    assert run(arguments, inputs(texts)).status == 0


def test_mutation_ignores_path_coverage_omitted_by_the_tool_scope() -> None:
    texts = {
        "exceptions.toml": entry("src/*.rs", "mutation"),
        "mutants.json": "[]",
        "eligible.json": json.dumps([
            {"file": "src/lib.rs", "name": "omitted"}
        ]),
    }
    arguments = (
        "rust-mutation",
        "mutants.json",
        "outcomes.json",
        "--eligible=eligible.json",
    )
    assert run(arguments, inputs(texts)).status == 0
