from checks.core.stale import Finding, stale_issues
from tests.helpers import entry, exceptions_of


def test_an_unchecked_path_leaves_its_matching_exceptions_undecided() -> None:
    exceptions = exceptions_of(
        entry("src/**", "STR001") + entry("src/a.py", "STR001")
    )
    issues = stale_issues(exceptions.entries, (), ("src/b.py",))
    assert tuple(issue.path for issue in issues) == (
        "exceptions.toml (src/a.py, STR001)",
    )


def test_each_overlapping_exception_can_cover_the_same_finding() -> None:
    exceptions = exceptions_of(
        entry("src/**", "STR001") + entry("src/a.py", "STR001:f")
    )
    assert not stale_issues(
        exceptions.entries, (Finding("src/a.py", "STR001:f"),)
    )


def test_each_unused_name_needs_its_own_finding() -> None:
    exceptions = exceptions_of(
        entry("a.py", "unused") + 'names = ["one", "two"]\n'
    )
    issues = stale_issues(
        exceptions.entries, (Finding("a.py", "unused", "two"),)
    )
    assert len(issues) == 1
    assert "`one`" in next(iter(issues)).message
