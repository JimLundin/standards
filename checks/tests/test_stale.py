from ordered.types import FrozenList
from standards_testkit.helpers import entry, load

from checks.base.stale import Finding, reported, stale_exceptions
from checks.base.values import Finding as Reported


def test_an_unchecked_path_leaves_its_matching_exceptions_undecided() -> None:
    exceptions = load(entry("src/**", "STR001") + entry("src/a.py", "STR001"))
    issues = stale_exceptions(exceptions.entries, (), ("src/b.py",))
    assert FrozenList(issue.path for issue in issues) == (
        "exceptions.toml (src/a.py, STR001)",
    )


def test_a_rule_judges_only_the_exceptions_it_owns() -> None:
    exceptions = load(
        entry("b.py", "api") + entry("a.py", "api") + entry("c.py", "box")
    )
    found = (Finding("a.py", "api"),)
    issues = stale_exceptions(exceptions.entries, found, rule="api")
    assert FrozenList(issue.entry for issue in issues) == ("b.py, api",)


def test_each_overlapping_exception_can_cover_the_same_finding() -> None:
    exceptions = load(entry("src/**", "STR001") + entry("src/a.py", "STR001:f"))
    assert not stale_exceptions(
        exceptions.entries, (Finding("src/a.py", "STR001:f"),)
    )


def test_each_unused_name_needs_its_own_finding() -> None:
    exceptions = load(entry("a.py", "unused") + 'names = ["one", "two"]\n')
    issues = stale_exceptions(
        exceptions.entries, (Finding("a.py", "unused", "two"),)
    )
    assert len(issues) == 1
    assert "`one`" in next(iter(issues)).message


def test_a_rule_reports_the_same_findings_as_lines_and_records() -> None:
    exceptions = load(entry("src/b.ts", "api"))
    stale = stale_exceptions(exceptions.entries, ())
    found = (
        Reported("api", "exports too much", "src/a.ts", 12),
        Reported("api", "has no entry", "src/c.ts"),
        Reported("api", "nowhere"),
    )
    outcome = reported(found, stale)
    assert outcome.lines == (
        "src/a.ts:12: exports too much",
        "src/c.ts: has no entry",
        "nowhere",
        "exceptions.toml (src/b.ts, api): matches no finding; fix: remove the entry",
        "Found 4 issues",
    )
    assert outcome.status == 1
    assert outcome.findings == (
        *found,
        Reported(
            "stale-exception",
            "(src/b.ts, api) matches no finding; fix: remove the entry",
            "exceptions.toml",
        ),
    )


def test_a_rule_without_findings_passes_with_its_summary() -> None:
    outcome = reported((), passing="no shell")
    assert outcome.lines == ("no shell",)
    assert outcome.status == 0
    assert not outcome.findings


def test_a_rule_without_findings_passes_by_default() -> None:
    assert reported(()).lines == ("All checks passed",)
