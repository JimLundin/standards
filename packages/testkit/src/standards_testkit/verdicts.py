lazy from collections.abc import Sequence

from checks.base.values import Verdict
from checks.plan.declaration import Command, Whole
from std.collections import FrozenList
lazy from checks.plan.declaration import Check, Context


def ran(
    check: Check, *, given: Context, selected: Sequence[str] = ()
) -> Verdict:
    match check.run:
        case Command():
            raise AssertionError(check.name)
        case Verdict() as verdict:
            return verdict
        case Whole(run=run):
            return run(given)
        case step:
            return step(given, selected=FrozenList(selected))
