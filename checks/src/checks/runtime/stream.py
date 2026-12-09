import json
from dataclasses import asdict
from typing import Final
lazy from collections.abc import Callable

lazy from checks.plan.results import RunResult, UnitResult

COMPACT: Final = (",", ":")


def emit(
    write: Callable[[str], object], record: UnitResult | RunResult
) -> None:
    _ = write(f"{json.dumps(asdict(record), separators=COMPACT)}\n")
