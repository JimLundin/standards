from typing import Final, final
lazy from collections.abc import Mapping, Sequence

from checks.base.mutation import Fate, Tally, tallied
from checks.base.values import Finding, normalized
from pydantic import ConfigDict, with_config
from pydantic.alias_generators import to_camel
from std.collections import FrozenList, FrozenOrderedDict
from std.record import record
from std.result import Err, Ok, Result
from std.schema import Malformed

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
camel_record: Final = with_config(ConfigDict(alias_generator=to_camel))


def stryker_tally(statuses: Sequence[str]) -> Tally:
    return tallied(
        FrozenList(
            fate for status in statuses if (fate := STRYKER_FATES.get(status))
        )
    )


@final
@record
class Line:
    line: int


@final
@camel_record
@record
class VitestCase:
    full_name: str
    status: str
    failure_messages: Sequence[str] = ()
    location: Line | None = None


@final
@camel_record
@record
class VitestFile:
    name: str
    status: str
    assertion_results: Sequence[VitestCase]
    message: str = ""


@final
@camel_record
@record
class VitestReport:
    test_results: Sequence[VitestFile]


@final
@record
class StrykerLocation:
    start: Line


@final
@camel_record
@record
class StrykerMutant:
    mutator_name: str
    status: str
    location: StrykerLocation
    replacement: str = ""


@final
@record
class StrykerFile:
    mutants: Sequence[StrykerMutant]


@final
@record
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
        rule="vitest",
        message=f"{case.full_name}: {failure}" if failure else case.full_name,
        path=path,
        line=case.location.line if case.location else None,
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
    return FrozenList((Finding(rule="vitest", message=message, path=path),))


def vitest(report: VitestReport, *, root: str) -> FrozenList[Finding]:
    return FrozenList(
        finding
        for file in report.test_results
        for finding in test_file(root, file=file)
    )


def survivor(path: str, *, mutant: StrykerMutant, fate: str) -> Finding:
    replacement = first_line(mutant.replacement)
    return Finding(
        rule=f"stryker/{mutant.status}",
        message=f"{mutant.mutator_name} mutant {fate}"
        + (f": {replacement}" if replacement else ""),
        path=path,
        line=mutant.location.start.line,
    )


def stryker(report: StrykerReport, *, root: str) -> FrozenList[Finding]:
    return FrozenList(
        survivor(relative(root, path=path), mutant=mutant, fate=fate)
        for path, file in report.files.items()
        for mutant in file.mutants
        if (fate := UNSCORED.get(mutant.status)) is not None
    )


def stryker_scores(
    report: StrykerReport, *, root: str
) -> FrozenOrderedDict[str, Tally]:
    return FrozenOrderedDict(
        (
            relative(root, path=path),
            stryker_tally(FrozenList(mutant.status for mutant in file.mutants)),
        )
        for path, file in report.files.items()
    )


def vitest_report(
    report: Result[VitestReport, Malformed] | None, *, root: str
) -> Result[FrozenList[Finding], Malformed]:
    if report is None:
        return Ok(value=FrozenList())
    if isinstance(report, Err):
        return report
    return Ok(value=vitest(report.value, root=root))
