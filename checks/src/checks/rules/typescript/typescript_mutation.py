from dataclasses import dataclass, field
from typing import Literal
lazy from collections.abc import Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedSet

from checks.base.decoding import decode_json
from checks.base.exceptions import MUTATION, Exceptions
from checks.base.stale import Finding, stale_issues
from checks.base.values import Outcome, normalized
from checks.rules.typescript.typescript_layers import Layer, Mapped
from checks.rules.typescript.typescript_stale import audited_entries, result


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


def mutation_scope(source: str, cwd: str) -> FrozenOrderedSet[str]:
    return FrozenOrderedSet(
        normalized(path).removeprefix(f"{normalized(cwd)}/")
        for path in decode_json(source, list[str])
    )


@dataclass(frozen=True, slots=True)
class MutationRun:
    report: str
    scope: str
    cwd: str
    layer_maps: FrozenList[str] = field(default_factory=FrozenList)
    files: FrozenList[str] = field(default_factory=FrozenList)


def mutation(ran: MutationRun, exceptions: Exceptions) -> Outcome:
    files = decode_json(ran.report, MutationReport).files
    checked = mutation_scope(ran.scope, ran.cwd)
    candidates = ran.files + FrozenList(
        item.get("path")
        for layer_map in ran.layer_maps
        for item in decode_json(layer_map, list[Mapped])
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
    return result(
        stale_issues(audited_entries(MUTATION, exceptions), found, unchecked)
    )
