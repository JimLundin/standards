from dataclasses import dataclass
from typing import Final, final
lazy from collections.abc import Mapping, Sequence

from checks.base.mutation import Fate, Tally, tallied
from checks.base.schema import Malformed, camel_record, valid
from checks.base.values import Finding, normalized, required
from standards_runtime.ordered import FrozenList, FrozenOrderedDict

UNSCORED: Final = FrozenOrderedDict({
    "Survived": "survived",
    "NoCoverage": "ran under no test",
})
STRYKER_FATES: Final[FrozenOrderedDict[str, Fate]] = FrozenOrderedDict({
    "Killed": "killed",
    "Timeout": "killed",
    "Survived": "survived",
    "NoCoverage": "uncovered",
})


def stryker_tally(statuses: Sequence[str]) -> Tally:
    return tallied(
        FrozenList(
            fate for status in statuses if (fate := STRYKER_FATES.get(status))
        )
    )


@final
@dataclass(frozen=True, slots=True)
class Line:
    line: int


@final
@camel_record
@dataclass(frozen=True, slots=True)
class VitestCase:
    full_name: str
    status: str
    failure_messages: Sequence[str] = ()
    location: Line | None = None


@final
@camel_record
@dataclass(frozen=True, slots=True)
class VitestFile:
    name: str
    status: str
    assertion_results: Sequence[VitestCase]
    message: str = ""


@final
@camel_record
@dataclass(frozen=True, slots=True)
class VitestReport:
    test_results: Sequence[VitestFile]


@final
@dataclass(frozen=True, slots=True)
class StrykerLocation:
    start: Line


@final
@camel_record
@dataclass(frozen=True, slots=True)
class StrykerMutant:
    mutator_name: str
    status: str
    location: StrykerLocation
    replacement: str = ""


@final
@dataclass(frozen=True, slots=True)
class StrykerFile:
    mutants: Sequence[StrykerMutant]


@final
@dataclass(frozen=True, slots=True)
class StrykerReport:
    files: Mapping[str, StrykerFile]


def first_line(text: str) -> str:
    first, *_ = (*text.strip().splitlines(), "")
    return first


def relative(root: str, *, path: str) -> str:
    return normalized(path).removeprefix(f"{normalized(root)}/")


def failed_test(path: str, *, case: VitestCase) -> Finding:
    failure = first_line(next(iter(case.failure_messages), ""))
    return Finding(
        "vitest",
        f"{case.full_name}: {failure}" if failure else case.full_name,
        path,
        case.location.line if case.location else None,
    )


def test_file(root: str, *, file: VitestFile) -> FrozenList[Finding]:
    path = relative(root, path=file.name)
    cases = FrozenList(
        failed_test(path, case=case)
        for case in file.assertion_results
        if case.status == "failed"
    )
    if cases or file.status != "failed":
        return cases
    message = first_line(file.message) or "the test file failed"
    return FrozenList((Finding("vitest", message, path),))


def vitest(
    report: VitestReport | Malformed, *, root: str
) -> FrozenList[Finding]:
    checked = valid(report)
    return FrozenList(
        finding
        for file in checked.test_results
        for finding in test_file(root, file=file)
    )


def survivor(path: str, *, mutant: StrykerMutant) -> Finding:
    replacement = first_line(mutant.replacement)
    return Finding(
        f"stryker/{mutant.status}",
        f"{mutant.mutator_name} mutant {required(UNSCORED, key=mutant.status)}"
        + (f": {replacement}" if replacement else ""),
        path,
        mutant.location.start.line,
    )


def stryker(
    report: StrykerReport | Malformed, *, root: str
) -> FrozenList[Finding]:
    checked = valid(report)
    return FrozenList(
        survivor(relative(root, path=path), mutant=mutant)
        for path, file in checked.files.items()
        for mutant in file.mutants
        if mutant.status in UNSCORED
    )


def stryker_scores(
    report: StrykerReport | Malformed, *, root: str
) -> FrozenOrderedDict[str, Tally]:
    return FrozenOrderedDict(
        (
            relative(root, path=path),
            stryker_tally(FrozenList(mutant.status for mutant in file.mutants)),
        )
        for path, file in valid(report).files.items()
    )


def vitest_report(
    report: VitestReport | Malformed | None, *, root: str
) -> FrozenList[Finding]:
    return vitest(report, root=root) if report is not None else FrozenList()
