from dataclasses import dataclass, field
from typing import Final, final
lazy from collections.abc import Mapping, Sequence

from checks.base.catalog import CORE
from standards_runtime.ordered import FrozenList, FrozenOrderedDict
lazy from checks.base.catalog import Catalog, Entry
lazy from checks.base.values import Outcome

NO_FILES: Final[FrozenOrderedDict[str, str]] = FrozenOrderedDict()


@final
@dataclass(frozen=True, slots=True)
class Found:
    rule: str
    path: str | None = None
    line: int | None = None


@final
@dataclass(frozen=True, slots=True)
class Ran:
    statuses: FrozenList[str]
    findings: FrozenList[Found] = field(default_factory=FrozenList)


@final
@dataclass(frozen=True, slots=True)
class Recorded:
    output: str
    status: int = 0


NO_RECORDS: Final[FrozenOrderedDict[str, Recorded]] = FrozenOrderedDict()


@final
@dataclass(frozen=True, slots=True)
class Case:
    rule: str
    unit: str
    files: Mapping[str, str] = NO_FILES
    findings: FrozenList[Found] = field(default_factory=FrozenList)
    recorded: Mapping[str, Recorded] = NO_RECORDS
    record: str = ""
    removed: FrozenList[str] = field(default_factory=FrozenList)

    @property
    def name(self) -> str:
        return f"{self.rule}-{'fails' if self.findings else 'passes'}"

    @property
    def expected(self) -> Ran:
        status = "failed" if self.findings else "passed"
        return Ran(FrozenList((status,)), self.findings)


def own(catalog: Catalog) -> FrozenList[Entry]:
    return FrozenList(entry for entry in catalog.entries if entry not in CORE)


def covered(
    catalog: Catalog, *, entry: Entry, cases: Sequence[Case], failing: bool
) -> bool:
    return any(
        bool(case.findings) == failing and catalog.entry(case.rule) == entry
        for case in cases
    )


def uncovered(
    catalog: Catalog, *, entries: Sequence[Entry], cases: Sequence[Case]
) -> FrozenList[str]:
    return FrozenList(
        f"`{entry.kind}` has no {kind} case"
        for entry in entries
        for kind, failing in (("failing", True), ("passing", False))
        if not covered(catalog, entry=entry, cases=cases, failing=failing)
    )


def misnamed(cases: Sequence[Case]) -> FrozenList[str]:
    return FrozenList(
        f"`{case.name}` expects no finding of `{case.rule}`"
        for case in cases
        if case.findings
        and all(found.rule != case.rule for found in case.findings)
    )


def gaps(
    catalog: Catalog, *, entries: Sequence[Entry], cases: Sequence[Case]
) -> FrozenList[str]:
    return uncovered(catalog, entries=entries, cases=cases) + misnamed(cases)


def within(folder: str, *, paths: Sequence[str]) -> FrozenList[str]:
    prefix = "" if folder == "." else f"{folder}/"
    return FrozenList(
        path.removeprefix(prefix) for path in paths if path.startswith(prefix)
    )


def reported(outcome: Outcome) -> Ran:
    return Ran(
        FrozenList(("failed" if outcome.status else "passed",)),
        FrozenList(
            Found(finding.rule, finding.path, finding.line)
            for finding in outcome.findings
        ),
    )
