from dataclasses import replace
from typing import final
lazy from collections.abc import Sequence

from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
from standards_runtime.records import record
from standards_runtime.results import Err

from checks.base.git_index import project_entries
from checks.plan.selection import chosen_units
from checks.runtime.git import worktree
from checks.runtime.keying import context_of
from checks.runtime.runner import executed
lazy from checks.base.values import Verdict
lazy from checks.plan.declaration import Context, Unit
lazy from checks.runtime.package import Run
lazy from checks.runtime.runner import Host


@final
@record
class Fixed:
    check: str
    changed: FrozenList[str]
    verdict: Verdict
    log: str | None = None


def blobs(project: str) -> FrozenOrderedDict[str, str]:
    taken = worktree(project)
    if isinstance(taken, Err):
        return FrozenOrderedDict()
    return FrozenOrderedDict(
        (entry.path, entry.blob) for entry in project_entries(taken.value)
    )


def fixed(host: Host, *, context: Context, unit: Unit) -> Fixed:
    before = blobs(context.project)
    ran = executed(
        host,
        context=context,
        unit=replace(unit, run=unit.fix),
        selected=FrozenList(),
    )
    after = blobs(context.project)
    changed = FrozenList(
        path for path, blob in after.items() if before.get(path) != blob
    )
    return Fixed(
        check=unit.check,
        changed=changed,
        verdict=ran.verdict,
        log=ran.logged.log if ran.logged is not None else None,
    )


def refixed(
    host: Host, *, context: Context, unit: Unit, earlier: Fixed
) -> Fixed:
    later = fixed(host, context=context, unit=unit)
    return replace(
        later,
        changed=FrozenList(
            FrozenOrderedSet((*earlier.changed, *later.changed))
        ),
    )


def settled(
    host: Host, *, context: Context, units: Sequence[Unit]
) -> FrozenList[Fixed]:
    first = FrozenList(
        (unit, fixed(host, context=context, unit=unit)) for unit in units
    )
    if not any(found.changed for _, found in first[1:]):
        return FrozenList(found for _, found in first)
    return FrozenList(
        refixed(host, context=context, unit=unit, earlier=earlier)
        for unit, earlier in first
    )


def fixes(started: Run, *, host: Host) -> FrozenList[Fixed]:
    context = context_of(started)
    declared = chosen_units(
        started.selection, units=started.package.units(context)
    )
    return settled(
        host,
        context=context,
        units=FrozenList(unit for unit in declared if unit.fix),
    )
