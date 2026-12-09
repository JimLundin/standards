from typing import Final
lazy from collections.abc import Sequence

import pytest
from hypothesis import given
from hypothesis import strategies as st
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.base.values import (
    Outcome,
    absolute,
    listing,
    matches,
    normalized,
    posix,
    reach,
    relative,
    required,
    stamped_status,
    summarized,
    text,
)

segments: Final = st.lists(
    st.sampled_from(("a", "b", ".", "..", "")), max_size=6
)


def test_defaults_are_empty() -> None:
    assert Outcome() == Outcome(FrozenList(), 0, FrozenOrderedDict())


def test_matches_uses_full_path_globs() -> None:
    assert matches("src/a/b.py", "src/**")
    assert matches("src/a.py", "src/*.py")
    assert not matches("src/a/b.py", "src/*.py")
    assert not matches("x/src/a.py", "src/*.py")


def test_posix_and_absolute() -> None:
    assert posix("a\\b\\c") == "a/b/c"
    assert absolute("knip.json", "C:\\work") == "C:/work/knip.json"
    assert absolute("C:\\x\\knip.json", "/home") == "C:/x/knip.json"
    assert absolute("/etc/knip.json", "/home") == "/etc/knip.json"
    assert absolute("d:/x", "/home") == "d:/x"
    assert absolute("ab:/x", "/home") == "/home/ab:/x"


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("a/./b", "a/b"),
        ("a/b/../c", "a/c"),
        ("/a/../../b", "/b"),
        ("../a", "../a"),
        ("a/../../b", "../b"),
        ("a//b", "a/b"),
        ("C:\\x\\..\\y", "C:/y"),
        ("./a", "a"),
        ("", ""),
    ],
)
def test_normalized(path: str, expected: str) -> None:
    assert normalized(path) == expected


@given(segments)
def test_normalized_is_idempotent_and_drops_dots(parts: Sequence[str]) -> None:
    once = normalized("/".join(parts))
    assert normalized(once) == once
    assert "." not in once.split("/")


def test_summarized() -> None:
    assert summarized(()) == Outcome(FrozenList(("All checks passed",)), 0)
    assert summarized(("a", "b")) == Outcome(
        FrozenList(("a", "b", "Found 2 issues")), 1
    )


def test_text_of_a_file_not_read_is_empty() -> None:
    assert text({"a": "x"}, "a") == "x"
    assert not text({"a": "x"}, "b")


def test_normalized_keeps_leading_parents() -> None:
    assert normalized("../../a") == "../../a"
    assert normalized("a/../../../b") == "../../b"


@pytest.mark.parametrize(
    ("path", "found"),
    [
        ("/work/app/a.py", "app/a.py"),
        ("app/./b/../a.py", "app/a.py"),
        ("C:\\work\\a.py", "C:/work/a.py"),
        ("/elsewhere/a.py", "/elsewhere/a.py"),
    ],
)
def test_a_path_is_made_relative_to_its_directory(
    path: str, found: str
) -> None:
    assert relative(path, "/work/") == found


@pytest.mark.parametrize(
    ("stamp", "status"),
    [
        ("3\nproject\nstandards\n", 3),
        ("0\nproject\nstandards", 0),
        ("3\nproject\nother\n", None),
        ("3\nproject\n", None),
        ("3\nproject\nstandards\nmore\n", None),
        ("", None),
    ],
)
def test_a_stamp_gives_its_status_only_for_the_trees_it_measured(
    stamp: str, status: int | None
) -> None:
    assert stamped_status(stamp, ("project", "standards")) == status


def test_an_empty_stamp_has_no_status_even_for_no_trees() -> None:
    assert stamped_status("", ()) is None
    assert stamped_status("4\n", ()) == 4


def test_a_required_key_gives_its_value_even_when_the_value_is_none() -> None:
    assert required({"a": None}, "a") is None
    assert required({"a": 1}, "a") == 1
    with pytest.raises(KeyError) as missing:
        _ = required({"a": 1}, "b")
    assert missing.value.args == ("b",)


def test_reach_follows_edges_and_stops_at_names_without_any() -> None:
    edges = {"a": ("b",), "b": ("c", "a")}
    reached = reach(FrozenOrderedSet(("a",)), edges)
    assert reached == FrozenOrderedSet(("a", "b", "c"))
    assert reach(FrozenOrderedSet(("z",)), edges) == FrozenOrderedSet(("z",))


def test_a_listing_keeps_the_lines_that_hold_text() -> None:
    assert listing(("a", "", "b")) == Outcome(FrozenList(("a", "b")))
