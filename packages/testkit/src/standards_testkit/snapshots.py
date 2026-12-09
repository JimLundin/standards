from dataclasses import dataclass, replace
from typing import final
lazy from collections.abc import Callable, Iterable, Mapping, Sequence

from checks.runtime import schemas
from standards_runtime.ordered import FrozenList
lazy from checks.base.schema import Records, Wanted
lazy from checks.rules.repository.drift import Snapshot
lazy from checks.runtime.schemas import Kinds

from standards_testkit.drift import bare

type Want = Callable[[Snapshot], Iterable[Wanted]]


@final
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
        laid = bare(
            project, standards=standards, files=files, resolved=resolved
        )

        def wanted(records: Records) -> FrozenList[Wanted]:
            return FrozenList(self.want(replace(laid, records=records)))

        return replace(laid, records=schemas.staged(self.kinds, want=wanted))
