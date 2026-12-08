import hashlib
from dataclasses import dataclass
lazy from collections.abc import Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedDict

from checks.plan.results import PASSING
lazy from checks.plan.declaration import Unit
lazy from checks.plan.results import Status, Tier
lazy from checks.plan.selection import Plan, Planned, Scoped
lazy from checks.plan.suites import Suite

MULTIPLE = 4
FLOOR = 600
CEILING = 3600
HOUR = 3600
MINUTE = 60
CEILING_VARIABLE = "STANDARDS_UNIT_BUDGET"
OVER = "over budget"


@dataclass(frozen=True, slots=True)
class Ceiling:
    seconds: int = CEILING
    error: str | None = None


def ceiling_of(value: str | None) -> Ceiling:
    given = value if value is not None else str(CEILING)
    if given.isdecimal() and not given.startswith("0"):
        return Ceiling(int(given))
    return Ceiling(
        error=(
            f"{CEILING_VARIABLE} is {given}; fix: give the seconds a unit"
            " may run"
        )
    )


def budget_of(last: int | None, ceiling: int) -> int:
    if last is None:
        return ceiling
    return min(max(last * MULTIPLE, FLOOR), ceiling)


def span(seconds: int) -> str:
    hours, rest = divmod(seconds, HOUR)
    minutes, left = divmod(rest, MINUTE)
    if hours:
        return f"{hours}h {minutes:02d}m"
    return f"{minutes}m {left:02d}s" if minutes else f"{left}s"


def over_budget(elapsed: int, budget: int, log: str) -> str:
    return f"{OVER}: {span(elapsed)} of {span(budget)}; log: {log}"


def place_of(origin: str, prefix: str, language: str) -> str:
    place = f"{origin} {prefix} {language}"
    return hashlib.sha256(place.encode()).hexdigest()[:32]


def durations_of(text: str) -> FrozenOrderedDict[str, int]:
    return FrozenOrderedDict(
        (name, int(seconds))
        for line in text.splitlines()
        for seconds, _, name in (line.partition("\t"),)
        if seconds.isdecimal() and name
    )


def durations_text(lasted: Mapping[str, int]) -> str:
    return "".join(f"{seconds}\t{name}\n" for name, seconds in lasted.items())


def took(
    lasted: Mapping[str, int], name: str, seconds: float
) -> FrozenOrderedDict[str, int]:
    return FrozenOrderedDict({**lasted, name: round(seconds)})


def lasted_after(
    lasted: Mapping[str, int], name: str, seconds: float | None, status: Status
) -> FrozenOrderedDict[str, int] | None:
    if seconds is None or status not in PASSING:
        return None
    return took(lasted, name, seconds)


def run_line(name: str, last: int | None, ceiling: int) -> str:
    budget = span(budget_of(last, ceiling))
    said = (
        f"last took {span(last)}"
        if last is not None
        else "no recorded duration"
    )
    return f"plan: {name} run; {said}; budget {budget}"


def scoped_line(name: str, scoped: Scoped) -> str:
    return f"plan: {name} {scoped.scope} {scoped.action}"


def unit_lines(
    planned: Planned[Unit] | Planned[Suite],
    name: str,
    lasted: Mapping[str, int],
    ceiling: int,
) -> FrozenList[str]:
    runs = any(scoped.action == "run" for scoped in planned.scopes)
    settled = FrozenList(
        scoped_line(name, scoped)
        for scoped in planned.scopes
        if scoped.action != "run"
    )
    ran = (run_line(name, lasted.get(name), ceiling),) if runs else ()
    return FrozenList((*settled, *ran))


def named(plan: Plan) -> FrozenList[tuple[str, Planned[Unit] | Planned[Suite]]]:
    return FrozenList((
        *((planned.declared.check, planned) for planned in plan.checks),
        *((planned.declared.name, planned) for planned in plan.suites),
    ))


def running(plan: Plan) -> FrozenList[str]:
    return FrozenList(
        name
        for name, planned in named(plan)
        if any(scoped.action == "run" for scoped in planned.scopes)
    )


def estimate(names: Sequence[str], lasted: Mapping[str, int]) -> str:
    known = FrozenList(lasted.get(name) for name in names)
    seconds = sum(last for last in known if last is not None)
    unknown = sum(1 for last in known if last is None)
    units = "1 unit" if len(names) == 1 else f"{len(names)} units"
    if not names:
        return "nothing"
    if unknown == len(names):
        return f"{units}, none with a recorded duration"
    counted = f"{units}, about {span(seconds)}"
    if unknown:
        return f"{counted}, not counting {unknown} with no recorded duration"
    return counted


def plan_lines(
    tier: Tier, plan: Plan, lasted: Mapping[str, int], ceiling: int
) -> FrozenList[str]:
    return FrozenList((
        *(
            line
            for name, planned in named(plan)
            for line in unit_lines(planned, name, lasted, ceiling)
        ),
        f"plan: {tier} runs {estimate(running(plan), lasted)}",
    ))


def parents_of(table: str) -> FrozenOrderedDict[int, int]:
    return FrozenOrderedDict(
        (int(pid), int(parent.strip()))
        for line in table.splitlines()
        for pid, _, parent in (line.strip().partition(" "),)
        if pid.isdecimal() and parent.strip().isdecimal()
    )


def descendants(parents: Mapping[int, int], root: int) -> FrozenList[int]:
    return FrozenList(
        found
        for pid, parent in parents.items()
        if parent == root and pid != root
        for found in (pid, *descendants(parents, pid))
    )
