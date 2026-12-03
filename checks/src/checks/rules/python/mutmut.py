from dataclasses import dataclass, replace
lazy from collections.abc import Mapping, Sequence

from ordered import FrozenList, FrozenOrderedDict

from checks.base.decoding import decode_json
from checks.base.exceptions import MUTATION, Exceptions
from checks.base.stale import Finding as ExceptionFinding
from checks.base.values import Finding as Reported
from checks.base.values import Outcome, listing
from checks.rules.python.python_source import (
    stale_finding,
    stale_found,
    stale_line,
)


def module_files(module: str) -> FrozenList[str]:
    base = module.replace(".", "/")
    return FrozenList(
        f"{root}{base}{suffix}"
        for root in ("src/", "")
        for suffix in (".py", "/__init__.py")
    )


@dataclass(frozen=True, slots=True)
class MutmutMetadata:
    exit_code_by_key: Mapping[str, int | None]


def mutant_metadata(path: str) -> str:
    return f"mutants/{path}.meta"


@dataclass(frozen=True, slots=True)
class MutmutResult:
    line: str
    file: str | None
    paths: FrozenList[str]
    incomplete: bool


def mutant_result(line: str, paths: Mapping[str, str]) -> MutmutResult:
    key, _, status = line.strip().partition(": ")
    file = paths.get(key)
    module, _, _ = key.rpartition(".")
    owned = FrozenList((file,)) if file else module_files(module)
    incomplete = status in {
        "not checked",
        "check was interrupted by user",
        "skipped",
    }
    return MutmutResult(line, file, owned, incomplete)


@dataclass(frozen=True, slots=True)
class MutmutRun:
    results: str
    log: str
    metadata: Mapping[str, str]


def filter_mutmut(
    ran: MutmutRun, paths: Sequence[str], exceptions: Exceptions
) -> Outcome:
    metadata = FrozenOrderedDict(
        (path, decode_json(data, MutmutMetadata).exit_code_by_key)
        for path in paths
        if (data := ran.metadata.get(mutant_metadata(path))) is not None
    )
    by_key = FrozenOrderedDict(
        (key, path) for path, keys in metadata.items() for key in keys
    )
    found = FrozenList(
        mutant_result(line, by_key) for line in ran.results.splitlines()
    )
    kept = FrozenList(
        result
        for result in found
        if not any(exceptions.covers(MUTATION, file) for file in result.paths)
    )
    unchecked = FrozenList((
        *(
            path
            for path in paths
            if path not in metadata
            or f"Unsupported syntax in {path} (" in ran.log
        ),
        *(
            path
            for result in found
            if result.incomplete
            for path in result.paths
        ),
    ))
    evidence = FrozenList(
        ExceptionFinding(path, MUTATION)
        for result in found
        if not result.incomplete
        for path in result.paths
    )
    stale = stale_found(
        MUTATION, FrozenList(metadata), exceptions, evidence, unchecked
    )
    outcome = listing((
        *(result.line for result in kept),
        *(stale_line(issue) for issue in stale),
    ))
    return replace(
        outcome,
        findings=FrozenList((
            *(
                Reported(MUTATION, result.line.strip(), result.file)
                for result in kept
                if result.line.strip()
            ),
            *(stale_finding(MUTATION, issue) for issue in stale),
        )),
    )
