from dataclasses import dataclass, replace
lazy from collections.abc import Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.base.exceptions import MUTATION, Exceptions
from checks.base.schema import Malformed, valid
from checks.base.stale import Finding as ExceptionFinding
from checks.base.values import Finding as Reported
from checks.base.values import Outcome, listing
from checks.rules.python.python_source import (
    stale_finding,
    stale_found,
    stale_line,
)


KILLED = "killed"


def mutant_names(module: str) -> FrozenList[str]:
    stem, _, _ = module.partition(".py")
    inside = stem.removeprefix("src/").removesuffix("/__init__")
    dotted = inside.replace("/", ".")
    return FrozenList((f"{dotted}.x_", f"{dotted}.x\u01c1"))


def mutant_patterns(modules: Sequence[str]) -> FrozenList[str]:
    return FrozenList(
        f"{name}*" for module in modules for name in mutant_names(module)
    )


@dataclass(frozen=True, slots=True)
class MutmutMetadata:
    exit_code_by_key: Mapping[str, int | None]


def mutant_metadata(path: str) -> str:
    return f"mutants/{path}.meta"


STATUS_BY_EXIT_CODE: FrozenOrderedDict[int | None, str] = FrozenOrderedDict({
    1: KILLED,
    3: KILLED,
    0: "survived",
    5: "no tests",
    2: "check was interrupted by user",
    None: "not checked",
    33: "no tests",
    34: "skipped",
    35: "suspicious",
    36: "timeout",
    37: "caught by type check",
    -24: "timeout",
    24: "timeout",
    152: "timeout",
    255: "timeout",
    -11: "segfault",
    -9: "segfault",
})
INCOMPLETE = FrozenOrderedSet((
    "not checked",
    "check was interrupted by user",
    "skipped",
))


def status_of(code: int | None) -> str:
    return STATUS_BY_EXIT_CODE.get(code, "suspicious")


@dataclass(frozen=True, slots=True)
class MutmutResult:
    key: str
    status: str
    file: str

    def text(self) -> str:
        return f"{self.key}: {self.status}"

    def incomplete(self) -> bool:
        return self.status in INCOMPLETE


@dataclass(frozen=True, slots=True)
class MutmutRun:
    log: str
    metadata: Mapping[str, MutmutMetadata | Malformed]


def mutmut_results(
    metadata: Mapping[str, Mapping[str, int | None]],
) -> FrozenList[MutmutResult]:
    return FrozenList(
        MutmutResult(key, status, path)
        for path, codes in metadata.items()
        for key, code in codes.items()
        if (status := status_of(code)) != KILLED
    )


def filter_mutmut(
    ran: MutmutRun, paths: Sequence[str], exceptions: Exceptions
) -> Outcome:
    metadata = FrozenOrderedDict(
        (path, valid(data).exit_code_by_key)
        for path in paths
        if (data := ran.metadata.get(mutant_metadata(path))) is not None
    )
    found = mutmut_results(metadata)
    kept = FrozenList(
        result
        for result in found
        if not exceptions.covers(MUTATION, result.file)
    )
    unchecked = FrozenList((
        *(
            path
            for path in paths
            if path not in metadata
            or f"Unsupported syntax in {path} (" in ran.log
        ),
        *(result.file for result in found if result.incomplete()),
    ))
    evidence = FrozenList(
        ExceptionFinding(result.file, MUTATION)
        for result in found
        if not result.incomplete()
    )
    stale = stale_found(
        MUTATION, FrozenList(metadata), exceptions, evidence, unchecked
    )
    outcome = listing((
        *(result.text() for result in kept),
        *(stale_line(issue) for issue in stale),
    ))
    return replace(
        outcome,
        findings=FrozenList((
            *(
                Reported(MUTATION, result.text(), result.file)
                for result in kept
            ),
            *(stale_finding(MUTATION, issue) for issue in stale),
        )),
    )
