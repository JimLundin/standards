from itertools import starmap
lazy from collections.abc import Mapping, Sequence

from checks.base.exceptions import Issue
from checks.rules.repository.drift import Snapshot
from ordered.types import FrozenList, FrozenOrderedDict

from standards_testkit.fixes import assert_each_names_the_fix


def issues(*entries: tuple[str, str, str]) -> FrozenList[Issue]:
    found = FrozenList(
        Issue(
            path,
            (
                f"{problem}, or, if it can't apply, a `drift:{key}` exception"
                " with its reason"
            ),
            f"drift:{key}",
        )
        for path, key, problem in entries
    )
    assert_each_names_the_fix(found)
    return found


def refused(*entries: tuple[str, str]) -> FrozenList[Issue]:
    found = FrozenList(starmap(Issue, entries))
    assert_each_names_the_fix(found)
    return found


def bare(
    project: Mapping[str, str],
    standards: Mapping[str, str],
    files: Sequence[str] = (),
    resolved: Mapping[str, str] | None = None,
) -> Snapshot:
    return Snapshot(
        FrozenList(files or FrozenList(project)),
        FrozenOrderedDict(project),
        FrozenOrderedDict(standards),
        FrozenOrderedDict(resolved or {}),
    )
