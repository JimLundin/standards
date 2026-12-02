from ordered import FrozenList

from checks.gates.shared import SCC
lazy from checks.plan.tools import Tool


def tools(_: str) -> FrozenList[Tool]:
    return FrozenList((SCC,))
