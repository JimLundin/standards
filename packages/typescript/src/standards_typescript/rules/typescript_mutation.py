import json
from dataclasses import dataclass, field
from typing import Literal
lazy from collections.abc import Mapping, Sequence

from checks.base.exceptions import MUTATION, Exceptions
from checks.base.package_json import (
    Manifests,
    PackageManifest,
    load_package_json,
)
from checks.base.schema import JsonValue, Malformed, camel_record, valid
from checks.base.stale import Finding, stale_exceptions
from checks.base.values import Finding as Reported
from checks.base.values import Outcome, normalized, required
from checks.plan import units
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet
lazy from checks.base.git_index import File

from standards_typescript.rules.typescript_layers import Layer, Mapped, manifest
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


INCREMENTAL = "node_modules/.cache/standards/stryker-incremental.json"


@camel_record
@dataclass(frozen=True, slots=True)
class Incremental:
    files: Mapping[str, JsonValue]
    test_files: Mapping[str, JsonValue] = field(
        default_factory=FrozenOrderedDict[str, JsonValue]
    )


def incremental_file(scope: str) -> str:
    named = "" if scope == "." else f"-{scope.replace('/', '-')}"
    return f"reports/stryker-incremental{named}.json"


def encoded(
    files: Mapping[str, JsonValue], tests: Mapping[str, JsonValue]
) -> str:
    return json.dumps({"files": {**files}, "testFiles": {**tests}})


def merged(found: Sequence[Incremental | Malformed]) -> Outcome:
    kept = FrozenList(map(valid, found))
    return Outcome(
        writes=FrozenOrderedDict({
            INCREMENTAL: encoded(
                {
                    path: file
                    for each in kept
                    for path, file in each.files.items()
                },
                {
                    path: file
                    for each in kept
                    for path, file in each.test_files.items()
                },
            )
        })
    )


def split(
    ran: Incremental | Malformed,
    owners: Mapping[str, str],
    selected: Sequence[str],
) -> Outcome:
    report = valid(ran)
    return Outcome(
        writes=FrozenOrderedDict(
            (
                incremental_file(scope),
                encoded(
                    {
                        path: file
                        for path, file in report.files.items()
                        if owners.get(path, ".") == scope
                    },
                    report.test_files,
                ),
            )
            for scope in selected
        )
    )


def skipped(
    owners: Mapping[str, str], selected: Sequence[str]
) -> FrozenList[str]:
    return FrozenList(
        path for path, scope in owners.items() if scope not in selected
    )


def credited(
    findings: Sequence[Reported],
    owners: Mapping[str, str],
    selected: Sequence[str],
) -> FrozenList[str]:
    owning = FrozenOrderedSet(
        owners.get(str(finding.path)) for finding in findings
    )
    if not owning or None in owning:
        return FrozenList()
    return FrozenList(scope for scope in selected if scope not in owning)


def declared(manifests: Manifests, scope: str) -> PackageManifest:
    folder = "" if scope == units.PROJECT else scope
    return load_package_json(manifests.get(manifest(folder)))


def depended(found: PackageManifest) -> FrozenList[str]:
    return FrozenList((
        *(found.get("dependencies") or {}),
        *(found.get("devDependencies") or {}),
        *(found.get("peerDependencies") or {}),
    ))


def dependencies(
    manifests: Manifests, scopes: Sequence[str]
) -> FrozenOrderedDict[str, FrozenList[str]]:
    named = FrozenOrderedDict(
        (declared(manifests, scope).get("name"), scope)
        for scope in scopes
        if scope != units.PROJECT
    )
    return FrozenOrderedDict(
        (
            scope,
            FrozenList(
                required(named, name)
                for name in depended(declared(manifests, scope))
                if name in named
            ),
        )
        for scope in scopes
    )


def package_inputs(
    files: Sequence[File],
    owners: Mapping[str, str],
    manifests: Manifests,
    scopes: Sequence[str],
) -> FrozenOrderedDict[str, str]:
    return units.package_inputs(
        files,
        owners,
        dependencies(manifests, scopes),
        FrozenList(map(incremental_file, scopes)),
    )
