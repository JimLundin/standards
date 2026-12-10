lazy from collections.abc import Sequence

from checks.base.values import Verdict
from checks.plan.declaration import Command
from standards_runtime.collections import FrozenList
lazy from checks.plan.declaration import Check, Context


def ran(
    check: Check, *, given: Context, selected: Sequence[str] = ()
) -> Verdict:
    match check.run:
        case Command():
            raise AssertionError(check.name)
        case Verdict() as verdict:
            return verdict
        case step:
            return step(given, selected=FrozenList(selected))
