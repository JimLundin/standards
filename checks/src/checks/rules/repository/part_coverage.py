import hashlib
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import final
lazy from collections.abc import Sequence

from ordered.types import FrozenList, FrozenOrderedSet

from checks.base.exceptions import PARTS
from checks.base.sides import language_of
from checks.base.stale import reported
from checks.base.values import Finding
from checks.rules.repository.script_mode import stale
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.values import Outcome


@final
@dataclass(frozen=True, slots=True)
class Gated:
    language: str
    path: str


def coverage_version(paths: Sequence[str]) -> str:
    listed = "".join(f"{path}\0" for path in paths)
    return hashlib.sha256(listed.encode(errors="surrogateescape")).hexdigest()


def gates(part: Gated, path: str) -> bool:
    return part.language == language_of(path) and PurePosixPath(
        path
    ).is_relative_to(part.path)


def uncovered(
    paths: Sequence[str], parts: Sequence[Gated]
) -> FrozenOrderedSet[str]:
    return FrozenOrderedSet(
        path
        for path in paths
        if language_of(path) is not None
        and not any(gates(part, path) for part in parts)
    )


def advice(path: str) -> str:
    return (
        f"is {language_of(path)} source that no `[[part]]` in"
        " checks.toml gates; fix: declare a part of that language whose"
        " `path` holds it, or move it into one"
    )


def checked(
    paths: Sequence[str], parts: Sequence[Gated], exceptions: Exceptions
) -> Outcome:
    found = uncovered(paths, parts)
    return reported(
        FrozenList(
            Finding(PARTS, advice(path), path)
            for path in found
            if not exceptions.covers(PARTS, path)
        ),
        stale(exceptions, PARTS, found),
    )
