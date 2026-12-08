from dataclasses import dataclass, field
from typing import Literal
lazy from collections.abc import Mapping, Sequence

from checks.base.exceptions import MUTATION, Exceptions
from checks.base.schema import Malformed, valid
from checks.base.sides import side_of
from checks.base.stale import Finding, stale_exceptions
from checks.base.values import Finding as Reported
from checks.base.values import Outcome, matches, normalized
from ordered.types import FrozenList, FrozenOrderedSet

from standards_typescript.rules.typescript_layers import (
    Layer,
    Mapped,
    alternatives,
)
from standards_typescript.rules.typescript_stale import audited_entries, result


@dataclass(frozen=True, slots=True)
class Mutant:
    status: Literal[
        "Pending",
        "Killed",
        "Timeout",
        "Survived",
        "NoCoverage",
        "RuntimeError",
        "CompileError",
        "Ignored",
    ]


@dataclass(frozen=True, slots=True)
class MutationFile:
    mutants: Sequence[Mutant]


@dataclass(frozen=True, slots=True)
class MutationReport:
    files: Mapping[str, MutationFile]


def mutation_scope(
    scope: Sequence[str] | Malformed, cwd: str
) -> FrozenOrderedSet[str]:
    return FrozenOrderedSet(
        normalized(path).removeprefix(f"{normalized(cwd)}/")
        for path in valid(scope)
    )


@dataclass(frozen=True, slots=True)
class MutationRun:
    report: MutationReport | Malformed
    scope: Sequence[str] | Malformed
    cwd: str
    layer_maps: FrozenList[Sequence[Mapped] | Malformed] = field(
        default_factory=FrozenList
    )
    files: FrozenList[str] = field(default_factory=FrozenList)


def mutation(ran: MutationRun, exceptions: Exceptions) -> Outcome:
    files = valid(ran.report).files
    checked = mutation_scope(ran.scope, ran.cwd)
    candidates = ran.files + FrozenList(
        item.get("path")
        for layer_map in ran.layer_maps
        for item in valid(layer_map)
        if item.get("layer") == Layer.CORE
    )
    unchecked = FrozenList(
        path for path in candidates if path not in checked
    ) + FrozenList(
        normalized(path)
        for path, info in files.items()
        if any(mutant.status == "Pending" for mutant in info.mutants)
    )
    found = FrozenList(
        Finding(normalized(path), MUTATION)
        for path, info in files.items()
        if any(
            mutant.status in {"Survived", "NoCoverage"}
            for mutant in info.mutants
        )
    )
    entries = audited_entries(MUTATION, exceptions)
    return result(stale_exceptions(entries, found, unchecked))


def globbed(path: str, globs: Sequence[str]) -> bool:
    return any(
        matches(path, alternative)
        for glob in globs
        for alternative in alternatives(glob)
    )


def mutated_by(path: str, globs: Sequence[str]) -> bool:
    return globbed(
        path, FrozenList(glob for glob in globs if not glob.startswith("!"))
    ) and not globbed(
        path, FrozenList(glob[1:] for glob in globs if glob.startswith("!"))
    )


def mutable(scripts: Sequence[str], globs: Sequence[str]) -> FrozenList[str]:
    return FrozenList(
        path
        for path in scripts
        if side_of(path) == "sources" and mutated_by(path, globs)
    )


def skipped(sources: Sequence[str], selected: Sequence[str]) -> FrozenList[str]:
    if not selected:
        return FrozenList()
    return FrozenList(path for path in sources if path not in selected)


def credited(
    findings: Sequence[Reported], selected: Sequence[str]
) -> FrozenList[str]:
    owning = FrozenOrderedSet(str(finding.path) for finding in findings)
    if not owning or not owning <= FrozenOrderedSet(selected):
        return FrozenList()
    return FrozenList(path for path in selected if path not in owning)
