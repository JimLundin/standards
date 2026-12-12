from pathlib import PurePosixPath
from typing import Final

from librarian.core.keys import CheckName
from std.collections import FrozenList, FrozenOrderedDict

from checks.base.values import Finding
from checks.plan.attribution import (
    Attributed,
    Unplaced,
    Untracked,
    attributed,
    passed,
)
from checks.plan.reads import Keyed, Unit

TRACKED: Final = PurePosixPath("src/app.py")
MANIFEST: Final = PurePosixPath("package.json")
EMPTY: Final = PurePosixPath("src/__init__.py")
UNTRACKED: Final = PurePosixPath("build/out.py")
LINES_EACH: Final = 10
FILES: Final = FrozenOrderedDict({
    TRACKED: FrozenList(("first", "second")),
    EMPTY: FrozenList[str](),
    MANIFEST: FrozenList(("manifest",)),
})


def owner(
    path: PurePosixPath, /, *, line: int | None
) -> FrozenList[str] | Untracked:
    match FILES.get(path), line:
        case None, _:
            return Untracked()
        case subjects, None:
            return subjects
        case subjects, held:
            return subjects[held // LINES_EACH : held // LINES_EACH + 1]


def finding(
    path: PurePosixPath | None = None, line: int | None = None
) -> Finding:
    return Finding(rule="F401", message="unused", path=path, line=line)


def test_a_finding_with_a_line_fails_its_owner() -> None:
    early = finding(TRACKED, 3)
    late = finding(TRACKED, 12)

    assert attributed((early, late, early), owner=owner) == Attributed(
        failed=FrozenOrderedDict({
            "first": FrozenList((early, early)),
            "second": FrozenList((late,)),
        }),
        unplaced=FrozenList(),
    )


def test_a_finding_without_a_line_fails_every_subject_of_its_file() -> None:
    whole = finding(TRACKED)

    assert attributed((whole,), owner=owner).failed == FrozenOrderedDict({
        "first": FrozenList((whole,)),
        "second": FrozenList((whole,)),
    })


def test_findings_no_subject_holds_are_unplaced() -> None:
    nowhere = (finding(), finding(UNTRACKED, 1), finding(EMPTY, 1))

    assert attributed(nowhere, owner=owner) == Attributed[str](
        failed=FrozenOrderedDict(),
        unplaced=FrozenList(Unplaced(finding=each) for each in nowhere),
    )


FIRST: Final = Unit(check=CheckName("lint"), subject="first")
SECOND: Final = Unit(check=CheckName("lint"), subject="second")
RAN: Final = (Keyed(unit=FIRST, key="a"), Keyed(unit=SECOND, key="b"))
UNCHANGED: Final = FrozenOrderedDict({FIRST: "a", SECOND: "b"})


def test_units_that_ran_clean_and_kept_their_key_pass() -> None:
    clean = attributed((), owner=owner)

    assert passed(RAN, after=UNCHANGED, attributed=clean) == FrozenList(RAN)


def test_a_unit_with_a_finding_fails() -> None:
    failing = attributed((finding(TRACKED, 3),), owner=owner)

    assert passed(RAN, after=UNCHANGED, attributed=failing) == FrozenList(
        RAN[1:]
    )


def test_a_unit_whose_key_changed_or_vanished_fails() -> None:
    clean = attributed((), owner=owner)

    assert (
        passed(
            RAN, after=FrozenOrderedDict({FIRST: "edited"}), attributed=clean
        )
        == FrozenList()
    )


def test_an_unplaced_finding_fails_the_whole_run() -> None:
    unplaced = attributed((finding(),), owner=owner)

    assert passed(RAN, after=UNCHANGED, attributed=unplaced) == FrozenList()


def test_a_finding_outside_the_units_that_ran_fails_the_whole_run() -> None:
    outside = attributed((finding(MANIFEST),), owner=owner)

    assert passed(RAN, after=UNCHANGED, attributed=outside) == FrozenList()


def test_a_finding_inside_the_units_that_ran_fails_only_its_unit() -> None:
    inside = attributed((finding(TRACKED, 12),), owner=owner)

    assert passed(RAN, after=UNCHANGED, attributed=inside) == FrozenList(
        RAN[:1]
    )
