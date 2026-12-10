from dataclasses import dataclass, replace
from typing import final
lazy from collections.abc import Sequence

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.base.git_index import project_entries
from checks.base.values import required
from checks.plan.selection import chosen_units
from checks.runtime.git import worktree
from checks.runtime.keying import context_of
from checks.runtime.runner import executed
lazy from checks.base.values import Verdict
lazy from checks.plan.declaration import Context, Unit
lazy from checks.runtime.package import Run
lazy from checks.runtime.runner import Host


@final
@dataclass(frozen=True, slots=True)
class Fixed:
    check: str
    changed: FrozenList[str]
    verdict: Verdict
    log: str | None = None


def blobs(project: str) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(
        (entry.path, entry.blob) for entry in project_entries(worktree(project))
    )


def fixed(host: Host, context: Context, unit: Unit) -> Fixed:
    before = blobs(context.project)
    ran = executed(host, context, replace(unit, run=unit.fix), FrozenList())
    after = blobs(context.project)
    changed = FrozenList(
        path for path, blob in after.items() if before.get(path) != blob
    )
    return Fixed(unit.check, changed, ran.verdict, ran.log)


def settled(
    host: Host, context: Context, units: Sequence[Unit]
) -> FrozenList[Fixed]:
    first = FrozenList(fixed(host, context, unit) for unit in units)
    if not any(found.changed for found in first[1:]):
        return first
    earlier = FrozenOrderedDict((found.check, found.changed) for found in first)
    return FrozenList(
        replace(
            found,
            changed=FrozenList(
                FrozenOrderedSet((
                    *required(earlier, found.check),
                    *found.changed,
                ))
            ),
        )
        for found in (fixed(host, context, unit) for unit in units)
    )


def fixes(started: Run, host: Host) -> FrozenList[Fixed]:
    context = context_of(started)
    declared = chosen_units(started.selection, started.package.units(context))
    return settled(
        host, context, FrozenList(unit for unit in declared if unit.fix)
    )
