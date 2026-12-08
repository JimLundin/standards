from dataclasses import dataclass, field
from pathlib import Path
lazy from collections.abc import Callable, Mapping, Sequence

from checks.base.catalog import CORE
from checks.runtime.git import listed, repository
from ordered.types import FrozenList, FrozenOrderedDict
lazy from checks.base.catalog import Catalog, Entry
lazy from checks.base.values import Outcome

NO_FILES: FrozenOrderedDict[str, str] = FrozenOrderedDict()


@dataclass(frozen=True, slots=True)
class Found:
    rule: str
    path: str | None = None
    line: int | None = None


@dataclass(frozen=True, slots=True)
class Ran:
    statuses: FrozenList[str]
    findings: FrozenList[Found] = field(default_factory=FrozenList)


@dataclass(frozen=True, slots=True)
class Recorded:
    output: str
    status: int = 0


NO_RECORDS: FrozenOrderedDict[str, Recorded] = FrozenOrderedDict()


def recording(path: Path, status: int = 0) -> Recorded:
    return Recorded(path.read_text(encoding="utf-8"), status)


@dataclass(frozen=True, slots=True)
class Case:
    rule: str
    unit: str
    files: Mapping[str, str] = NO_FILES
    findings: FrozenList[Found] = field(default_factory=FrozenList)
    recorded: Mapping[str, Recorded] = NO_RECORDS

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
    catalog: Catalog, entry: Entry, cases: Sequence[Case], *, failing: bool
) -> bool:
    return any(
        bool(case.findings) == failing and catalog.entry(case.rule) == entry
        for case in cases
    )


def uncovered(
    catalog: Catalog, entries: Sequence[Entry], cases: Sequence[Case]
) -> FrozenList[str]:
    return FrozenList(
        f"`{entry.kind}` has no {kind} case"
        for entry in entries
        for kind, failing in (("failing", True), ("passing", False))
        if not covered(catalog, entry, cases, failing=failing)
    )


def misnamed(cases: Sequence[Case]) -> FrozenList[str]:
    return FrozenList(
        f"`{case.name}` expects no finding of `{case.rule}`"
        for case in cases
        if case.findings
        and all(found.rule != case.rule for found in case.findings)
    )


def gaps(
    catalog: Catalog, entries: Sequence[Entry], cases: Sequence[Case]
) -> FrozenList[str]:
    return uncovered(catalog, entries, cases) + misnamed(cases)


def example_files(example: Path) -> FrozenOrderedDict[str, str]:
    repo = repository(str(example))
    if repo is None:
        return FrozenOrderedDict()
    folder = example.resolve().relative_to(Path(repo.workdir).resolve())
    prefix = "" if folder == Path() else f"{folder.as_posix()}/"
    return FrozenOrderedDict(
        (path, (example / path).read_bytes().decode())
        for found in listed(repo.workdir)
        if found.startswith(prefix)
        for path in (found.removeprefix(prefix),)
    )


def laid(example: Path, case: Case) -> FrozenOrderedDict[str, str]:
    return example_files(example) | FrozenOrderedDict(case.files)


def ran(
    case: Case,
    project: Mapping[str, str],
    judge: Callable[[Case, Mapping[str, str]], Outcome],
) -> Ran:
    outcome = judge(case, project)
    return Ran(
        FrozenList(("failed" if outcome.status else "passed",)),
        FrozenList(
            Found(finding.rule, finding.path, finding.line)
            for finding in outcome.findings
        ),
    )
