from typing import Final
lazy from collections.abc import Mapping

import pytest
from checks.base.git_index import Entry, File, Snapshot
from checks.plan import units
from checks.plan.declaration import Context, Unit
from checks.plan.keys import Facts, Keys
from standards_runtime.ordered import FrozenList, FrozenOrderedDict

from standards_testkit.helpers import entry, exception_document
from standards_testkit.keyed import (
    TRUE,
    VERSIONS,
    context,
    derived,
    files,
    labelled,
    snapshot,
    unit,
)
from standards_testkit.planned import facts

BLOB: Final = "a1" + "0" * 38


def test_a_snapshot_tracks_each_file_under_its_prefix() -> None:
    tracked = FrozenList((Entry("app.py", "100644", BLOB),))
    assert snapshot({"app.py": "a1"}) == Snapshot(
        "/work", "", "tree", tracked, tracked, FrozenList()
    )
    nested = snapshot({"app.py": "a1"}, prefix="sub/", outside_blob="e")
    inside = FrozenList((Entry("sub/app.py", "100644", BLOB),))
    outside = Entry("outside.txt", "100644", "e" * 40)
    assert nested == Snapshot(
        "/work",
        "sub/",
        "tree",
        inside,
        FrozenList((*inside, outside)),
        FrozenList(),
    )
    assert snapshot({}, prefix="sub/").worktree == (
        Entry("outside.txt", "100644", "f" * 40),
    )


def test_a_context_reads_its_snapshot_at_the_pinned_versions() -> None:
    assert context(
        {"app.py": "a1"}, prefix="sub/", outside_blob="e"
    ) == Context(
        "/work",
        "/standards",
        VERSIONS,
        snapshot({"app.py": "a1"}, prefix="sub/", outside_blob="e"),
        "/logs",
    )
    assert context({}).snapshot == snapshot({})
    assert context({"app.py": "a1"}, prefix="sub/") == Context(
        "/work",
        "/standards",
        VERSIONS,
        snapshot({"app.py": "a1"}, prefix="sub/", outside_blob="f"),
        "/logs",
    )


def test_facts_are_of_the_tree_with_what_is_given() -> None:
    assert facts() == Facts(
        "python", "tree", "uv 0.13.8", "", FrozenOrderedDict(), None
    )
    text = entry("a.py", rule="unused")
    given = facts("rust", generated="g", exceptions=text)
    assert given == Facts(
        "rust",
        "tree",
        "uv 0.13.8",
        "g",
        FrozenOrderedDict(),
        exception_document(text),
    )


def test_a_unit_runs_true_on_the_project_with_its_tools() -> None:
    assert unit("lint", "RUFF") == Unit(
        "lint", "project", TRUE, tools=FrozenList(("RUFF",))
    )
    assert TRUE.argv == ("true",)


def test_keys_are_labelled_by_check_and_scope() -> None:
    found = Keys(FrozenOrderedDict({("lint", "."): "k1", ("test", "a"): "k2"}))
    assert labelled(found) == {"lint .": "k1", "test a": "k2"}
    with pytest.raises(AssertionError, match="broken"):
        _ = labelled(Keys(errors=FrozenList(("broken",))))


def test_files_are_the_tracked_entries_with_mode_and_blob() -> None:
    assert files({"app.py": "a1"}) == (File("app.py", f"100644 {BLOB}"),)


def test_a_derived_key_is_of_the_project_with_its_tool_and_input() -> None:
    def keyed(tools: Mapping[str, str], generated: str) -> str:
        return units.key(
            units.Context(
                "python",
                "tree",
                "uv 0.13.8",
                FrozenOrderedDict(tools),
                generated,
            ),
            check="lint",
            scope=units.PROJECT,
            inputs="inputs",
        )

    assert derived("python", check="lint", inputs="inputs") == keyed({}, "")
    assert derived(
        "python", check="lint", inputs="inputs", tool="0.1", generated="g"
    ) == keyed({"lint": "0.1"}, "g")
