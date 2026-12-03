from typing import TYPE_CHECKING

from ordered.types import FrozenList

from checks.core.exceptions import (
    API,
    EXCEPTIONS,
    EXCEPTIONS_FILE,
    exceptions_in,
)
from checks.core.stale import Finding, stale_issues
from checks.core.typescript_layers import Layer
from checks.core.typescript_measure import Failure, Reached, records, wanted
from checks.core.values import (
    Inputs,
    Outcome,
    Request,
    operands,
    summarized,
    text,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from checks.core.typescript_measure import Record

ONLY_DATA = "; the core's API takes only data"


def finding(item: Reached | Failure) -> str:
    match item:
        case Reached():
            return f"{item.path}:{item.line}: `{item.export}` {item.api}{ONLY_DATA}"
        case Failure():
            return f"{item.path}: cannot be judged: {item.error}"


def judged(items: Sequence[Record]) -> FrozenList[Reached | Failure]:
    return FrozenList(
        item
        for item in items
        if isinstance(item, (Reached, Failure)) and item.layer == Layer.CORE
    )


def request(arguments: Sequence[str], inputs: Inputs) -> Request:
    return Request(
        FrozenList((EXCEPTIONS, *operands(arguments))),
        documents=FrozenList((EXCEPTIONS_FILE,)),
        wanted=FrozenList(
            line
            for measures in operands(arguments)
            for line in wanted(text(inputs.texts, measures))
        ),
    )


def run(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    exceptions = exceptions_in(inputs)
    (measures,) = operands(arguments)
    items = judged(records(text(inputs.texts, measures), inputs.records))
    stale = stale_issues(
        FrozenList(entry for entry in exceptions.entries if entry.rule == API),
        FrozenList(
            Finding(item.path, API)
            for item in items
            if isinstance(item, Reached)
        ),
        FrozenList(item.path for item in items if isinstance(item, Failure)),
    )
    return summarized(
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
        )
        + FrozenList(f"{issue.path}: {issue.message}" for issue in stale)
    )
