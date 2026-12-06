from hashlib import sha256

import pytest
from checks.base.git_index import Entry, Snapshot, project_entries
from checks.base.schema import InvalidInputError
from checks.base.values import Finding
from ordered.types import FrozenList, FrozenOrderedDict

from standards_typescript.rules.generated import inside, listing_key
from standards_typescript.rules.node_commands import (
    NPX,
    stryker_argv,
    vitest_argv,
)
from standards_typescript.rules.typescript_format import (
    config_flags,
    selected_paths,
)
from tests.texts import vitest_report

PATHS = FrozenList(("a.ts", "web/b.ts", "api/c.ts", "README.md"))
OWNERS = FrozenOrderedDict({"a.ts": ".", "web/b.ts": "web", "api/c.ts": "api"})


def test_no_selection_formats_every_path() -> None:
    assert selected_paths(PATHS, OWNERS, ()) == PATHS


def test_a_selection_formats_its_packages_and_the_unowned_paths() -> None:
    assert selected_paths(PATHS, OWNERS, ("web",)) == ("web/b.ts", "README.md")
    assert selected_paths(PATHS, OWNERS, ("web", ".")) == (
        "a.ts",
        "web/b.ts",
        "README.md",
    )
    assert selected_paths(PATHS, OWNERS, ("other",)) == ("README.md",)


def test_the_standard_oxfmt_config_applies_only_without_a_project_one() -> None:
    assert config_flags((), "/s/.oxfmtrc.json") == (
        "--config=/s/.oxfmtrc.json",
    )
    assert config_flags((".oxfmtrc.json",), "/s/.oxfmtrc.json") == ()


def test_vitest_runs_fast_but_full_for_the_release() -> None:
    assert NPX == ("npx", "--no-install")
    assert vitest_argv("", "test", "/logs/test.json") == (
        "npx",
        "--no-install",
        "vitest",
        "run",
        "--mode",
        "fast",
        "--reporter=verbose",
        "--reporter=json",
        "--outputFile.json=/logs/test.json",
        "--includeTaskLocation",
    )
    assert vitest_argv(".cache/vitest.config.ts", "test-release", "r.json") == (
        "npx",
        "--no-install",
        "vitest",
        "run",
        "--config=.cache/vitest.config.ts",
        "--mode",
        "full",
        "--reporter=verbose",
        "--reporter=json",
        "--outputFile.json=r.json",
        "--includeTaskLocation",
    )


def test_stryker_runs_its_config_with_the_flags() -> None:
    assert stryker_argv("stryker.json", ("--logLevel", "info")) == (
        "npx",
        "--no-install",
        "stryker",
        "run",
        "stryker.json",
        "--logLevel",
        "info",
    )
    assert stryker_argv("s.json", ()) == (
        "npx",
        "--no-install",
        "stryker",
        "run",
        "s.json",
    )


def test_a_generated_folder_must_resolve_to_itself_inside_the_root() -> None:
    assert inside("gen", "/root/gen", "/root")
    assert inside("a/gen", "/root/a/gen", "/root")
    assert not inside("", "/root", "/root")
    assert not inside("", "/root/", "/root")
    assert not inside("gen", "/elsewhere/gen", "/root")
    assert not inside("link", "/root/gen", "/root")


def test_the_generated_key_digests_a_complete_listing_only() -> None:
    lines = (b"aa  ./gen/a\0", b"bb  ./gen/b\0")
    assert listing_key(lines) == sha256(b"".join(lines)).hexdigest()
    first, _ = lines
    assert listing_key((first,)) == sha256(first).hexdigest()
    assert listing_key(()) is None
    assert listing_key((*lines, None)) is None
    assert listing_key((None,)) is None


def test_a_missing_vitest_report_has_no_findings() -> None:
    assert vitest_report(None, "/root") == ()
    report = """{"testResults": [{
        "name": "/root/a.test.ts",
        "status": "failed",
        "assertionResults": [],
        "message": "boom"
    }]}"""
    assert vitest_report(report, "/root") == (
        Finding("vitest", "boom", "a.test.ts"),
    )
    with pytest.raises(InvalidInputError):
        _ = vitest_report("", "/root")


def test_a_failed_test_reports_the_first_line_of_its_first_failure() -> None:
    report = """{"testResults": [{
        "name": "/root/a.test.ts",
        "status": "failed",
        "assertionResults": [
            {"fullName": "a", "status": "failed"},
            {
                "fullName": "b",
                "status": "failed",
                "failureMessages": ["\\n expected 1\\n at a.ts\\n", "c"],
                "location": {"line": 7}
            },
            {"fullName": "c", "status": "passed"}
        ]
    }]}"""
    assert vitest_report(report, "/root") == (
        Finding("vitest", "a", "a.test.ts"),
        Finding("vitest", "b: expected 1", "a.test.ts", 7),
    )


def test_a_test_file_failing_without_a_message_says_it_failed() -> None:
    report = """{"testResults": [{
        "name": "/root/a.test.ts",
        "status": "failed",
        "assertionResults": [],
        "message": " "
    }]}"""
    assert vitest_report(report, "/root") == (
        Finding("vitest", "the test file failed", "a.test.ts"),
    )


def test_project_entries_are_empty_without_a_snapshot() -> None:
    inner = Entry("sub/a.ts", "100644", "a" * 40)
    outer = Entry("b.ts", "100644", "b" * 40)
    taken = Snapshot(
        "/work",
        "sub/",
        "tree",
        FrozenList(),
        FrozenList((inner, outer)),
        FrozenList(),
    )
    assert project_entries(None) == ()
    assert project_entries(taken) == (Entry("a.ts", "100644", "a" * 40),)
