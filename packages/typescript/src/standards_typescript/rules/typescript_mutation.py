from dataclasses import dataclass, field, replace
from typing import Literal, final
lazy from collections.abc import Mapping, Sequence

from checks.base.exceptions import MUTATION, Exceptions
from checks.base.schema import Malformed, valid
from checks.base.sides import side_of
from checks.base.stale import Finding, stale_exceptions
from checks.base.values import Finding as Reported
from checks.base.values import Outcome, Verdict, matches, normalized
from standards_runtime.ordered import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
lazy from checks.base.mutation import Tally

from standards_typescript.rules.reports import stryker_tally
from standards_typescript.rules.typescript_layers import (
    Layer,
    Mapped,
    alternatives,
)
from standards_typescript.rules.typescript_stale import audited_entries, result


@final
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


@final
@dataclass(frozen=True, slots=True)
class MutationFile:
    mutants: Sequence[Mutant]


@final
@dataclass(frozen=True, slots=True)
class MutationReport:
    files: Mapping[str, MutationFile]


def mutation_scope(
    scope: Sequence[str] | Malformed, *, cwd: str
) -> FrozenOrderedSet[str]:
    return FrozenOrderedSet(
        normalized(path).removeprefix(f"{normalized(cwd)}/")
        for path in valid(scope)
    )


@final
@dataclass(frozen=True, slots=True)
class MutationRun:
    report: MutationReport | Malformed
    scope: Sequence[str] | Malformed
    cwd: str
    layer_maps: FrozenList[Sequence[Mapped] | Malformed] = field(
        default_factory=FrozenList
    )
    files: FrozenList[str] = field(default_factory=FrozenList)


def mutation(ran: MutationRun, *, exceptions: Exceptions) -> Outcome:
    files = valid(ran.report).files
    checked = mutation_scope(ran.scope, cwd=ran.cwd)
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
        if not stryker_tally(
            FrozenList(mutant.status for mutant in info.mutants)
        ).passes()
    )
    entries = audited_entries(MUTATION, exceptions=exceptions)
    return result(stale_exceptions(entries, found=found, unchecked=unchecked))


def globbed(path: str, *, globs: Sequence[str]) -> bool:
    return any(
        matches(path, glob=alternative)
        for glob in globs
        for alternative in alternatives(glob)
    )


def mutated_by(path: str, *, globs: Sequence[str]) -> bool:
    return globbed(
        path,
        globs=FrozenList(glob for glob in globs if not glob.startswith("!")),
    ) and not globbed(
        path,
        globs=FrozenList(glob[1:] for glob in globs if glob.startswith("!")),
    )


def mutable(scripts: Sequence[str], *, globs: Sequence[str]) -> FrozenList[str]:
    return FrozenList(
        path
        for path in scripts
        if side_of(path) == "sources" and mutated_by(path, globs=globs)
    )


def skipped(
    sources: Sequence[str], *, selected: Sequence[str]
) -> FrozenList[str]:
    if not selected:
        return FrozenList()
    return FrozenList(path for path in sources if path not in selected)


def scored(
    scores: Mapping[str, Tally], *, survivors: Sequence[Reported], status: int
) -> Outcome:
    return Outcome(
        FrozenList(f"{path}: {tally.text()}" for path, tally in scores.items()),
        max(status, int(not all(tally.passes() for tally in scores.values()))),
        findings=FrozenList(survivors),
    )


def credited(
    scores: Mapping[str, Tally],
    *,
    findings: Sequence[Reported],
    selected: Sequence[str],
) -> FrozenList[str]:
    failing = FrozenOrderedSet((
        *(path for path, tally in scores.items() if not tally.passes()),
        *(str(finding.path) for finding in findings),
    ))
    if not failing or not failing <= FrozenOrderedSet(selected):
        return FrozenList()
    return FrozenList(path for path in selected if path not in failing)


def credit(
    verdict: Verdict,
    *,
    scores: Mapping[str, Tally],
    found: Sequence[Reported],
    audited: Sequence[Reported],
    selected: Sequence[str],
) -> Verdict:
    passed = credited(scores, findings=audited, selected=selected)
    if verdict.status == "failed" and not passed:
        return verdict
    return replace(
        verdict, passed=passed, owned=owned(found, selected=selected)
    )


def owned(
    findings: Sequence[Reported], *, selected: Sequence[str]
) -> FrozenOrderedDict[str, FrozenList[Reported]]:
    return FrozenOrderedDict(
        (path, FrozenList(found for found in findings if found.path == path))
        for path in selected
    )
