from typing import Final
lazy from collections.abc import Mapping

import pytest
from checks.base.git_index import Entry, File, Snapshot
from checks.base.schema import EMPTY_MAPPING
from checks.plan import digests
from checks.plan.declaration import Check, Context
from checks.plan.keys import Facts, Keys
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.results import Ok

from standards_testkit.helpers import PINS, entry, exception_document
from standards_testkit.keyed import (
    LANGUAGES,
    TRUE,
    check,
    context,
    derived,
    files,
    labelled,
    snapshot,
)
from standards_testkit.planned import facts

BLOB: Final = "a1" + "0" * 38


def test_a_snapshot_tracks_each_file_under_its_prefix() -> None:
    tracked = FrozenList((Entry(path="app.py", mode="100644", blob=BLOB),))
    assert snapshot(FrozenOrderedDict({"app.py": "a1"})) == Snapshot(
        root="/work",
        prefix="",
        tree="tree",
        index=tracked,
        worktree=tracked,
        ignored=FrozenList(),
    )
    nested = snapshot(
        FrozenOrderedDict({"app.py": "a1"}), prefix="sub/", outside_blob="e"
    )
    inside = FrozenList((Entry(path="sub/app.py", mode="100644", blob=BLOB),))
    outside = Entry(path="outside.txt", mode="100644", blob="e" * 40)
    assert nested == Snapshot(
        root="/work",
        prefix="sub/",
        tree="tree",
        index=inside,
        worktree=FrozenList((*inside, outside)),
        ignored=FrozenList(),
    )
    assert snapshot(EMPTY_MAPPING, prefix="sub/").worktree == (
        Entry(path="outside.txt", mode="100644", blob="f" * 40),
    )


def test_a_context_reads_its_snapshot_at_the_pinned_versions() -> None:
    assert context(
        FrozenOrderedDict({"app.py": "a1"}), prefix="sub/", outside_blob="e"
    ) == Context(
        project="/work",
        standards="/standards",
        pins=PINS,
        snapshot=Ok(
            value=snapshot(
                FrozenOrderedDict({"app.py": "a1"}),
                prefix="sub/",
                outside_blob="e",
            )
        ),
        logs="/logs",
        languages=LANGUAGES,
    )
    assert context(EMPTY_MAPPING).snapshot == Ok(value=snapshot(EMPTY_MAPPING))
    assert context(
        FrozenOrderedDict({"app.py": "a1"}), prefix="sub/"
    ) == Context(
        project="/work",
        standards="/standards",
        pins=PINS,
        snapshot=Ok(
            value=snapshot(
                FrozenOrderedDict({"app.py": "a1"}),
                prefix="sub/",
                outside_blob="f",
            )
        ),
        logs="/logs",
        languages=LANGUAGES,
    )


def test_facts_are_of_the_tree_with_what_is_given() -> None:
    assert facts() == Facts(
        language="python",
        standards="tree",
        toolchain="uv 0.13.8",
        generated="",
        packages=FrozenOrderedDict(),
        exceptions=None,
    )
    text = entry("a.py", rule="unused")
    given = facts("rust", generated="g", exceptions=text)
    assert given == Facts(
        language="rust",
        standards="tree",
        toolchain="uv 0.13.8",
        generated="g",
        packages=FrozenOrderedDict(),
        exceptions=exception_document(text),
    )


def test_a_check_runs_true_on_the_project_with_its_tools() -> None:
    assert check("lint", "RUFF") == Check(
        name="lint", scope="project", run=TRUE, tools=FrozenList(("RUFF",))
    )
    assert TRUE.argv == ("true",)


def test_keys_are_labelled_by_check_and_scope() -> None:
    found = Keys(
        keys=FrozenOrderedDict({("lint", "."): "k1", ("test", "a"): "k2"})
    )
    assert labelled(found) == FrozenOrderedDict({
        "lint .": "k1",
        "test a": "k2",
    })
    with pytest.raises(AssertionError, match="broken"):
        _ = labelled(Keys(errors=FrozenList(("broken",))))


def test_files_are_the_tracked_entries_with_mode_and_blob() -> None:
    assert files(FrozenOrderedDict({"app.py": "a1"})) == (
        File(path="app.py", blob=f"100644 {BLOB}"),
    )


def test_a_derived_key_is_of_the_project_with_its_tool_and_input() -> None:
    def keyed(tools: Mapping[str, str], generated: str) -> str:
        return digests.key(
            digests.Context(
                language="python",
                standards="tree",
                toolchain="uv 0.13.8",
                tools=FrozenOrderedDict(tools),
                input_key=generated,
            ),
            check="lint",
            scope=digests.PROJECT,
            inputs="inputs",
        )

    assert derived("python", check="lint", inputs="inputs") == keyed(
        EMPTY_MAPPING, ""
    )
    assert derived(
        "python", check="lint", inputs="inputs", tool="0.1", generated="g"
    ) == keyed(FrozenOrderedDict({"lint": "0.1"}), "g")
