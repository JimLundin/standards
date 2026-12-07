from dataclasses import dataclass, field
lazy from collections.abc import Callable, Mapping, Sequence
lazy from pathlib import Path

from checks.base.catalog import CORE
from checks.runtime.git import git
from ordered.types import FrozenList, FrozenOrderedDict
lazy from checks.base.catalog import Catalog, Entry

from standards_testkit.worktrees import tracked, write
lazy from standards_testkit.helpers import Gated

type Gate = Callable[[Path, str, str], Gated]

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
class Case:
    rule: str
    unit: str
    files: Mapping[str, str] = NO_FILES
    findings: FrozenList[Found] = field(default_factory=FrozenList)
    tier: str = "commit"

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


def lay(example: Path, case: Case, project: Path) -> None:
    listed = git(str(example), "ls-files").stdout.splitlines()
    write(
        project,
        FrozenOrderedDict(
            (path, (example / path).read_bytes().decode()) for path in listed
        ),
    )
    write(project, case.files)
    tracked(project)


def ran(case: Case, example: Path, project: Path, gate: Gate) -> Ran:
    lay(example, case, project)
    done = gate(project, case.tier, f"--checks={case.unit}")
    return Ran(
        done.outcome(case.unit),
        FrozenList(
            Found(finding.rule, finding.path, finding.line)
            for result in done.units
            if result.unit == case.unit
            for finding in result.findings
        ),
    )
