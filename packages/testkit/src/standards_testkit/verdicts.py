lazy from collections.abc import Sequence

from checks.base.values import Verdict
from checks.plan.declaration import Command
from standards_runtime.collections import FrozenList
lazy from checks.plan.declaration import Context, Unit


def ran(unit: Unit, *, given: Context, selected: Sequence[str] = ()) -> Verdict:
    match unit.run:
        case Command():
            raise AssertionError(unit.check)
        case Verdict() as verdict:
            return verdict
        case step:
            return step(given, selected=FrozenList(selected))
