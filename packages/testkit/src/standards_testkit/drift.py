from dataclasses import dataclass, replace
from itertools import starmap
lazy from collections.abc import Callable, Iterable, Mapping, Sequence

from checks.base.exceptions import Issue
from checks.rules.repository.drift import Snapshot
from checks.runtime import schemas
from ordered.types import FrozenList, FrozenOrderedDict
lazy from checks.base.schema import Records, Wanted
lazy from checks.runtime.schemas import Kinds

from standards_testkit.fixes import assert_each_names_the_fix

type Want = Callable[[Snapshot], Iterable[Wanted]]


@dataclass(frozen=True, slots=True)
class Snapshots:
    kinds: Kinds
    want: Want

    def __call__(
        self,
        project: Mapping[str, str],
        standards: Mapping[str, str],
        files: Sequence[str] = (),
        resolved: Mapping[str, str] | None = None,
    ) -> Snapshot:
        bare = Snapshot(
            FrozenList(files or tuple(project)),
            FrozenOrderedDict(project),
            FrozenOrderedDict(standards),
            FrozenOrderedDict(resolved or {}),
        )

        def wanted(records: Records) -> FrozenList[Wanted]:
            return FrozenList(self.want(replace(bare, records=records)))

        return replace(bare, records=schemas.staged(self.kinds, wanted))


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
