import json
from dataclasses import asdict
lazy from collections.abc import Callable

lazy from checks.plan.results import RunResult, UnitResult

COMPACT = (",", ":")


def emit(
    write: Callable[[str], object], record: UnitResult | RunResult
) -> None:
    _ = write(f"{json.dumps(asdict(record), separators=COMPACT)}\n")
