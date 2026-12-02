import json
from dataclasses import asdict
lazy from collections.abc import Callable

lazy from checks.plan.results import RunResult, UnitResult
lazy from checks.plan.verification import VerificationPlan

COMPACT = (",", ":")


def emit(
    write: Callable[[str], object], record: UnitResult | RunResult
) -> None:
    _ = write(f"{json.dumps(asdict(record), separators=COMPACT)}\n")


def answer(write: Callable[[str], object], plan: VerificationPlan) -> None:
    _ = write(f"{json.dumps(asdict(plan))}\n")
