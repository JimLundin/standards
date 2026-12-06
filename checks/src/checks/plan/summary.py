lazy from collections.abc import Sequence

from ordered.types import FrozenList, FrozenOrderedSet

from checks.base.values import Outcome
from checks.plan.results import FAILING, RunResult, Status, UnitResult

SLOWEST = 10
STATUSES: FrozenList[Status] = FrozenList((
    "passed",
    "failed",
    "flaky",
    "skipped",
    "recorded",
    "unproven",
))

type Entry = UnitResult | RunResult


def counted(names: Sequence[str]) -> FrozenList[str]:
    ranked = sorted(
        FrozenOrderedSet(names), key=lambda name: (-names.count(name), name)
    )
    return FrozenList(f"  {names.count(name)} {name}" for name in ranked)


def section(title: str, lines: Sequence[str]) -> FrozenList[str]:
    return FrozenList((f"{title}:", *lines) if lines else ())


def runs_line(runs: Sequence[RunResult]) -> str:
    told = ", ".join(f"{run.tier} {run.status}" for run in runs)
    return f"run: {told or 'no run record'}"


def units_line(units: Sequence[UnitResult]) -> str:
    statuses = FrozenList(unit.status for unit in units)
    told = ", ".join(
        f"{statuses.count(status)} {status}"
        for status in STATUSES
        if status in statuses
    )
    return f"units: {told or 'none'}"


def failing(unit: UnitResult) -> str:
    fix = f"; fix: {unit.fix}" if unit.fix else ""
    reason = unit.reason or "no reason given"
    return f"  {unit.status} {unit.unit} ({unit.scope}): {reason}{fix}"


type Timing = tuple[float, UnitResult]


def pace(timing: Timing) -> tuple[float, str, str]:
    seconds, unit = timing
    return -seconds, unit.unit, unit.scope


def slowest(units: Sequence[UnitResult]) -> FrozenList[str]:
    timings = FrozenList(
        (seconds, unit)
        for unit in units
        if (seconds := unit.seconds) is not None
    )
    ranked = sorted(timings, key=pace)
    return FrozenList(
        f"  {seconds:.2f}s {unit.unit} ({unit.scope})"
        for seconds, unit in ranked[:SLOWEST]
    )


def report(entries: Sequence[Entry]) -> FrozenList[str]:
    units = FrozenList(e for e in entries if isinstance(e, UnitResult))
    runs = FrozenList(e for e in entries if isinstance(e, RunResult))
    errors = FrozenList(f"  {error}" for run in runs for error in run.errors)
    failed = FrozenList(failing(u) for u in units if u.status in FAILING)
    findings = FrozenList((u.scope, f) for u in units for f in u.findings)
    return FrozenList((
        runs_line(runs),
        units_line(units),
        *section("errors", errors),
        *section("failing", failed),
        *section(
            "findings by rule", counted(FrozenList(f.rule for _, f in findings))
        ),
        *section(
            "findings by scope", counted(FrozenList(s for s, _ in findings))
        ),
        *section("slowest", slowest(units)),
    ))


def summary(entries: Sequence[Entry | None]) -> Outcome:
    for number, found in enumerate(entries, start=1):
        if found is None:
            message = f"checks summary: line {number} is no unit or run record"
            return Outcome(FrozenList((message,)), 2)
    return Outcome(report(FrozenList(e for e in entries if e is not None)))
