from typing import TYPE_CHECKING

from checks.base.stale import Finding, reported, stale_issues
from checks.base.values import Finding as Reported
from ordered.types import FrozenList
lazy from checks.base.schema import Records

from standards_typescript.rules.catalog import API
from standards_typescript.rules.typescript_layers import Layer
from standards_typescript.rules.typescript_measure import (
    Failure,
    Reached,
    records,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from checks.base.exceptions import Exceptions
    from checks.base.values import Outcome

    from standards_typescript.rules.typescript_measure import Record

ONLY_DATA = "; the core's API takes only data"


def finding(item: Reached | Failure) -> Reported:
    match item:
        case Reached():
            return Reported(
                API,
                f"`{item.export}` {item.api}{ONLY_DATA}",
                item.path,
                item.line,
            )
        case Failure():
            return Reported(API, f"cannot be judged: {item.error}", item.path)


def judged(items: Sequence[Record]) -> FrozenList[Reached | Failure]:
    return FrozenList(
        item
        for item in items
        if isinstance(item, (Reached, Failure)) and item.layer == Layer.CORE
    )


def run(measures: str, exceptions: Exceptions, known: Records) -> Outcome:
    items = judged(records(measures, known))
    stale = stale_issues(
        FrozenList(entry for entry in exceptions.entries if entry.rule == API),
        FrozenList(
            Finding(item.path, API)
            for item in items
            if isinstance(item, Reached)
        ),
        FrozenList(item.path for item in items if isinstance(item, Failure)),
    )
    return reported(
        FrozenList(
            finding(item)
            for item in sorted(
                items,
                key=lambda item: (
                    item.path,
                    item.line if isinstance(item, Reached) else 0,
                ),
            )
            if not exceptions.covers(API, item.path)
        ),
        stale,
    )
