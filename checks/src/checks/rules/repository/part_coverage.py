from pathlib import PurePosixPath
from typing import final
lazy from collections.abc import Sequence

from standards_runtime.collections import FrozenList, FrozenOrderedSet
from standards_runtime.records import record

from checks.base.exceptions import PARTS
from checks.base.items import UNNAMED
from checks.base.sides import language_of
from checks.base.stale import reported
from checks.base.values import Finding
from checks.rules.repository.script_mode import stale
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.values import Outcome


@final
@record
class Covering:
    language: str
    path: str


def covers(part: Covering, *, path: str) -> bool:
    return part.language == language_of(path) and PurePosixPath(
        path
    ).is_relative_to(part.path)


def uncovered(
    paths: Sequence[str], *, parts: Sequence[Covering]
) -> FrozenOrderedSet[str]:
    return FrozenOrderedSet(
        path
        for path in paths
        if language_of(path) is not None
        and not any(covers(part, path=path) for part in parts)
    )


def advice(path: str) -> str:
    return (
        f"is {language_of(path)} source that no `[[part]]` in"
        " checks.toml covers; fix: declare a part of that language whose"
        " `path` holds it, or move it into one"
    )


def checked(
    paths: Sequence[str], *, parts: Sequence[Covering], exceptions: Exceptions
) -> Outcome:
    found = uncovered(paths, parts=parts)
    return reported(
        FrozenList(
            Finding(rule=PARTS, message=advice(path), path=path)
            for path in found
            if not exceptions.covers(PARTS, path=path, item=UNNAMED)
        ),
        stale=stale(exceptions, rule=PARTS, paths=found),
    )
