from typing import Final

import pytest
from checks.base.git_index import Entry, File, Snapshot
from checks.base.schema import EMPTY_MAPPING
from checks.plan.declaration import Check, Command, Context
from standards_runtime.collections import FrozenList, FrozenOrderedDict

from standards_testkit.check_keys import (
    ROOT,
    Given,
    changed_keys,
    files_of,
    snapshot,
)
from standards_testkit.helpers import pinned
from standards_testkit.planned import labelled

BLOB: Final = "a1" + "0" * 38
TRUE: Final = Command(argv=FrozenList(("true",)))
LINT: Final = Check(
    name="lint", scope="project", run=TRUE, tools=FrozenList(("NODE",))
)


def test_a_snapshot_tracks_every_file_and_links_claude_md() -> None:
    tracked = FrozenList((
        Entry(path="app.py", mode="100644", blob=BLOB),
        Entry(path="CLAUDE.md", mode="120000", blob=BLOB),
    ))
    assert snapshot(
        FrozenOrderedDict({"app.py": "a1", "CLAUDE.md": "a1"})
    ) == Snapshot(
        root=ROOT,
        prefix="",
        tree="tree",
        index=tracked,
        worktree=tracked,
        ignored=FrozenList(),
    )


def test_the_files_of_a_snapshot_carry_mode_and_blob() -> None:
    assert files_of(FrozenOrderedDict({"app.py": "a1"})) == (
        File(path="app.py", blob=f"100644 {BLOB}"),
    )


def test_checks_are_labelled_by_check_and_scope_under_the_given_facts() -> None:
    plain = labelled(
        FrozenOrderedDict({"app.py": "a1"}),
        declared=(LINT,),
        given=Given(command_checks=""),
    )
    assert FrozenList(plain) == ("lint .",)
    differing = (
        Given(language="python", command_checks=""),
        Given(standards="other", command_checks=""),
        Given(toolchain="other", command_checks=""),
        Given(generated="g", command_checks=""),
        Given(pins=pinned(FrozenOrderedDict({"NODE": "1"})), command_checks=""),
    )
    for given in differing:
        assert (
            labelled(
                FrozenOrderedDict({"app.py": "a1"}),
                declared=(LINT,),
                given=given,
            )
            != plain
        )
    assert (
        labelled(
            FrozenOrderedDict({"app.py": "a2"}),
            declared=(LINT,),
            given=Given(command_checks=""),
        )
        != plain
    )


def test_exceptions_reach_the_keys_of_the_checks_they_cover() -> None:
    unused = Check(name="unused", scope="project", run=TRUE, side="sources")
    files = FrozenOrderedDict({"app.py": "a1", "tests/test_a.py": "a2"})
    mixed = '[[exception]]\npath = "**/*.py"\nrule = "unused"\nreason = "r"\n'
    assert labelled(
        files,
        declared=(unused,),
        given=Given(language="python", command_checks=""),
    ) != labelled(
        files,
        declared=(unused,),
        given=Given(language="python", exceptions=mixed, command_checks=""),
    )


def test_labelled_command_checks_join_the_checks() -> None:
    found = labelled(
        FrozenOrderedDict({"tools/scrub.py": "a1"}),
        declared=(LINT,),
        given=Given(pins=pinned(FrozenOrderedDict({"NODE": "1"}))),
    )
    assert "lint ." in found
    assert "command scrub" in found


def test_labelling_fails_on_key_errors() -> None:
    def untaken(_: Context) -> None:
        return None

    broken = Check(name="lint", scope="project", run=TRUE, inputs=untaken)
    with pytest.raises(AssertionError):
        _ = labelled(
            EMPTY_MAPPING, declared=(broken,), given=Given(command_checks="")
        )


def test_changed_keys_are_the_checks_whose_key_moved() -> None:
    before = FrozenOrderedDict({"a": "1", "b": "2", "c": "3"})
    assert changed_keys(
        before, after=FrozenOrderedDict({"a": "1", "b": "9"})
    ) == ("b", "c")
