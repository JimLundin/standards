from ordered import FrozenList

from checks.gates.shared import (
    SCC,
    docs,
    duplication,
    exceptions,
    mode,
    volume,
    workflow,
)
lazy from checks.plan.declaration import Context, Unit
lazy from checks.plan.tools import Tool


def tools(_: str) -> FrozenList[Tool]:
    return FrozenList((SCC,))


def units(context: Context) -> FrozenList[Unit]:
    return FrozenList((
        exceptions("python"),
        workflow(context),
        docs("doc-links", context),
        docs("glossary", context),
        mode(context),
        duplication(context, "python"),
        volume("py,pyw"),
    ))
