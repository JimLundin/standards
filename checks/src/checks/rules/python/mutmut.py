from dataclasses import dataclass, replace
lazy from collections.abc import Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedDict

from checks.base.exceptions import MUTATION, ExceptionEntry, Exceptions
from checks.base.schema import Malformed, valid
from checks.base.stale import Finding as ExceptionFinding
from checks.base.stale import stale_issues
from checks.base.values import Finding as Reported
from checks.base.values import Outcome, listing, matches
from checks.rules.python.python_source import stale_entries, stale_finding


def module_files(module: str) -> FrozenList[str]:
    base = module.replace(".", "/")
    return FrozenList(
        f"{root}{base}{suffix}"
        for root in ("src/", "")
        for suffix in (".py", "/__init__.py")
    )


def mutant_names(module: str) -> FrozenList[str]:
    stem, _, _ = module.partition(".py")
    inside = stem.removeprefix("src/").removesuffix("/__init__")
    dotted = inside.replace("/", ".")
    return FrozenList((f"{dotted}.x_", f"{dotted}.x\u01c1"))


def mutant_patterns(modules: Sequence[str]) -> FrozenList[str]:
    return FrozenList(
        f"{name}*" for module in modules for name in mutant_names(module)
    )


def module_results(results: str, modules: Sequence[str]) -> str:
    starts = tuple(name for module in modules for name in mutant_names(module))
    return "".join(
        f"{line}\n"
        for line in results.splitlines()
        if line.strip().startswith(starts)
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
    metadata: Mapping[str, MutmutMetadata | Malformed]


@dataclass(frozen=True, slots=True)
class StaleMutation:
    finding: Reported
    entry: ExceptionEntry


@dataclass(frozen=True, slots=True)
class MutmutJudgement:
    kept: FrozenList[MutmutResult]
    stale: FrozenList[StaleMutation]


def judge_mutmut(
    ran: MutmutRun, paths: Sequence[str], exceptions: Exceptions
) -> MutmutJudgement:
    metadata = FrozenOrderedDict(
        (path, valid(data).exit_code_by_key)
        for path in paths
        if (data := ran.metadata.get(mutant_metadata(path))) is not None
    )
    by_key = FrozenOrderedDict(
        (key, path) for path, keys in metadata.items() for key in keys
    )
    found = FrozenList(
        mutant_result(line, by_key) for line in ran.results.splitlines()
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
    return MutmutJudgement(
        FrozenList(
            result
            for result in found
            if not any(
                exceptions.covers(MUTATION, file) for file in result.paths
            )
        ),
        FrozenList(
            StaleMutation(stale_finding(MUTATION, issue), entry)
            for entry in stale_entries(
                MUTATION, FrozenList(metadata), exceptions
            )
            for issue in stale_issues((entry,), evidence, unchecked)
        ),
    )


def mutmut_outcome(judged: MutmutJudgement) -> Outcome:
    outcome = listing((
        *(result.line for result in judged.kept),
        *(stale.finding.message for stale in judged.stale),
    ))
    return replace(
        outcome,
        findings=FrozenList((
            *(
                Reported(MUTATION, result.line.strip(), result.file)
                for result in judged.kept
                if result.line.strip()
            ),
            *(stale.finding for stale in judged.stale),
        )),
    )


def owners(
    judged: MutmutJudgement, modules: Sequence[str]
) -> FrozenList[tuple[Reported, FrozenList[str]]]:
    return FrozenList((
        *(
            (
                Reported(MUTATION, result.line.strip(), result.file),
                FrozenList(path for path in modules if path in result.paths),
            )
            for result in judged.kept
            if result.line.strip()
        ),
        *(
            (
                stale.finding,
                FrozenList(
                    path for path in modules if matches(path, stale.entry.path)
                ),
            )
            for stale in judged.stale
        ),
    ))


def module_findings(
    judged: MutmutJudgement, modules: Sequence[str]
) -> FrozenOrderedDict[str, FrozenList[Reported]]:
    owned = owners(judged, modules)
    return FrozenOrderedDict(
        (
            module,
            FrozenList(
                finding
                for finding, paths in owned
                if module in paths or not paths
            ),
        )
        for module in modules
    )
