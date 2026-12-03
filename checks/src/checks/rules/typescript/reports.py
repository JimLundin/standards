from dataclasses import dataclass
lazy from collections.abc import Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedDict

from checks.base.decoding import camel_record, decode_json
from checks.base.values import Finding, normalized, required

UNSCORED = FrozenOrderedDict({
    "Survived": "survived",
    "NoCoverage": "ran under no test",
})


@dataclass(frozen=True, slots=True)
class Line:
    line: int


@camel_record
@dataclass(frozen=True, slots=True)
class VitestCase:
    full_name: str
    status: str
    failure_messages: Sequence[str] = ()
    location: Line | None = None


@camel_record
@dataclass(frozen=True, slots=True)
class VitestFile:
    name: str
    status: str
    assertion_results: Sequence[VitestCase]
    message: str = ""


@camel_record
@dataclass(frozen=True, slots=True)
class VitestReport:
    test_results: Sequence[VitestFile]


@dataclass(frozen=True, slots=True)
class StrykerLocation:
    start: Line


@camel_record
@dataclass(frozen=True, slots=True)
class StrykerMutant:
    mutator_name: str
    status: str
    location: StrykerLocation
    replacement: str = ""


@dataclass(frozen=True, slots=True)
class StrykerFile:
    mutants: Sequence[StrykerMutant]


@dataclass(frozen=True, slots=True)
class StrykerReport:
    files: Mapping[str, StrykerFile]


def first_line(text: str) -> str:
    return next(iter(text.strip().splitlines()), "")


def relative(root: str, path: str) -> str:
    return normalized(path).removeprefix(f"{normalized(root)}/")


def failed_test(path: str, case: VitestCase) -> Finding:
    failure = first_line(next(iter(case.failure_messages), ""))
    return Finding(
        "vitest",
        f"{case.full_name}: {failure}" if failure else case.full_name,
        path,
        case.location.line if case.location else None,
    )


def test_file(root: str, file: VitestFile) -> FrozenList[Finding]:
    path = relative(root, file.name)
    cases = FrozenList(
        failed_test(path, case)
        for case in file.assertion_results
        if case.status == "failed"
    )
    if cases or file.status != "failed":
        return cases
    message = first_line(file.message) or "the test file failed"
    return FrozenList((Finding("vitest", message, path),))


def vitest(text: str, root: str) -> FrozenList[Finding]:
    report = decode_json(text, VitestReport)
    return FrozenList(
        finding
        for file in report.test_results
        for finding in test_file(root, file)
    )


def survivor(path: str, mutant: StrykerMutant) -> Finding:
    replacement = first_line(mutant.replacement)
    return Finding(
        f"stryker/{mutant.status}",
        f"{mutant.mutator_name} mutant {required(UNSCORED, mutant.status)}"
        + (f": {replacement}" if replacement else ""),
        path,
        mutant.location.start.line,
    )


def stryker(text: str, root: str) -> FrozenList[Finding]:
    report = decode_json(text, StrykerReport)
    return FrozenList(
        survivor(relative(root, path), mutant)
        for path, file in report.files.items()
        for mutant in file.mutants
        if mutant.status in UNSCORED
    )


def vitest_report(text: str | None, root: str) -> FrozenList[Finding]:
    return vitest(text, root) if text is not None else FrozenList()
