import json
from dataclasses import dataclass, field, replace
from enum import StrEnum
lazy from collections.abc import Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.base.exceptions import SHELL, Exceptions
from checks.base.schema import (
    InvalidInputError,
    Malformed,
    Records,
    Schema,
    Wanted,
    accepted,
)
from checks.base.exceptions import Issue
from checks.base.stale import Finding, reported, stale_issues
from checks.base.values import Finding as Reported
from checks.base.values import Outcome, matches
from checks.rules.python import decisions as python_decisions
from checks.rules.python.purity import core_modules, in_shell
from checks.rules.rust.cargo import (
    CargoMetadata,
    CargoPackage,
    MetadataPayload,
    metadata_of,
    relative,
    source_of,
)
from checks.rules.typescript import typescript_measure
from checks.rules.typescript.typescript_layers import OUTER_LAYERS, Layer
lazy from checks.rules.python.pyproject import Pyproject

LIMIT = 2
SHARE = 0.25
FLOOR = 20
MEASURED_KINDS = FrozenOrderedSet((
    "bin",
    "lib",
    "rlib",
    "dylib",
    "cdylib",
    "staticlib",
    "proc-macro",
))
CARGO = "Cargo.toml"
PACKAGE = "package.json"
PYPROJECT = "pyproject.toml"
SHARED = "the shell makes"
MOVE = (
    "; fix: move the decisions into pure functions of the core and call them"
    " from the shell, or, if it can't apply, a `shell` exception with its"
    " reason"
)
UNMEASURED = "cannot be measured"
RUST_MEASURE = "make the file parse as Rust so rust-decisions measures it"
TYPESCRIPT_MEASURE = "make the file part of the TypeScript project so typescript-measure measures it"
PYTHON_MEASURE = "make the file parse as Python"
MEASURE_EXCEPTION = "or, if it can't apply, a `shell` exception with its reason"
SHELL_SHARE = "shell-share"


class Role(StrEnum):
    SHELL_FUNCTION = "the shell function"
    COMPONENT = "the component"


@dataclass(frozen=True, slots=True)
class Function:
    path: str
    line: int
    name: str
    decisions: int
    in_shell: bool
    role: Role


@dataclass(frozen=True, slots=True)
class Failure:
    path: str
    error: str
    fix: str = RUST_MEASURE


def package_targets(package: CargoPackage) -> FrozenList[tuple[str, bool]]:
    return FrozenList(
        (source_of(package, target), "bin" in target.kinds or package.shell)
        for target in package.targets
        if any(kind in MEASURED_KINDS for kind in target.kinds)
    )


def targets(metadata: CargoMetadata) -> FrozenOrderedDict[str, bool]:
    return FrozenOrderedDict(
        target
        for package in metadata.packages
        for target in package_targets(package)
    )


@dataclass(frozen=True, slots=True)
class DecisionRecord:
    path: str
    root: str
    error: str | None = None
    line: int | None = None
    function: str | None = None
    decisions: int | None = None


class MissingMeasurementsError(InvalidInputError):
    def __init__(self, path: str) -> None:
        super().__init__(
            f"rust-decisions record for {path} lacks function measurements"
        )


DECISION_RECORD: Schema[DecisionRecord] = Schema("DecisionRecord")


def measured(
    record: DecisionRecord, roots: Mapping[str, bool], root: str
) -> Function | Failure:
    path = relative(record.path, root)
    match record:
        case DecisionRecord(error=str() as error):
            return Failure(path, error)
        case DecisionRecord(
            line=int() as number,
            function=str() as name,
            decisions=int() as count,
        ):
            return Function(
                path,
                number,
                name,
                count,
                roots.get(record.root, False),
                Role.SHELL_FUNCTION,
            )
        case _:
            raise MissingMeasurementsError(path)


def measure_lines(measures: str) -> FrozenList[str]:
    return FrozenList(
        line
        for line in measures.splitlines()
        if line.strip() and not line.startswith("warning: ")
    )


def wanted(measures: str | None) -> FrozenList[Wanted]:
    return FrozenList(
        Wanted(DECISION_RECORD, line) for line in measure_lines(measures or "")
    )


def records(
    measures: str, metadata: CargoMetadata, known: Records
) -> FrozenList[Function | Failure]:
    roots = targets(metadata)
    root = metadata.root
    found = (
        measured(accepted(known, DECISION_RECORD, line), roots, root)
        for line in measure_lines(measures)
    )
    return FrozenList(dict.fromkeys(found))


def typescript_item(
    record: typescript_measure.Function | typescript_measure.Failure,
) -> Function | Failure:
    match record:
        case typescript_measure.Function():
            return Function(
                record.path,
                record.line,
                record.function,
                record.decisions,
                record.layer in OUTER_LAYERS,
                Role.COMPONENT
                if record.layer == Layer.UI
                else Role.SHELL_FUNCTION,
            )
        case typescript_measure.Failure():
            return Failure(record.path, record.error, TYPESCRIPT_MEASURE)


def typescript_records(
    text: str, known: Records
) -> FrozenList[Function | Failure]:
    return FrozenList(
        typescript_item(record)
        for record in typescript_measure.records(text, known)
        if isinstance(
            record, (typescript_measure.Function, typescript_measure.Failure)
        )
    )


def python_item(
    record: python_decisions.Function | python_decisions.Failure,
    cores: Sequence[str],
) -> Function | Failure:
    match record:
        case python_decisions.Function():
            return Function(
                record.path,
                record.line,
                record.function,
                record.decisions,
                in_shell(record.path, cores),
                Role.SHELL_FUNCTION,
            )
        case python_decisions.Failure():
            return Failure(record.path, record.error, PYTHON_MEASURE)


def python_records(
    pyproject: Pyproject | Malformed | None, sources: Mapping[str, str]
) -> FrozenList[Function | Failure]:
    cores = core_modules(pyproject)
    return FrozenList(
        python_item(record, cores)
        for record in python_decisions.records(sources)
    )


def functions(items: Sequence[Function | Failure]) -> FrozenList[Function]:
    return FrozenList(item for item in items if isinstance(item, Function))


def failures(items: Sequence[Function | Failure]) -> FrozenList[Failure]:
    return FrozenList(item for item in items if isinstance(item, Failure))


def shell_functions(items: Sequence[Function]) -> FrozenList[Function]:
    return FrozenList(item for item in items if item.in_shell)


def decisions(items: Sequence[Function]) -> int:
    return sum(item.decisions for item in items)


def complex_functions(
    items: Sequence[Function | Failure],
) -> FrozenList[Function]:
    return FrozenList(
        item
        for item in shell_functions(functions(items))
        if item.decisions > LIMIT
    )


def findings(
    items: Sequence[Function | Failure], exceptions: Exceptions
) -> FrozenList[Reported]:
    unmeasured = FrozenList(
        Reported(
            SHELL,
            f"{UNMEASURED}: {item.error}; fix: {item.fix}, {MEASURE_EXCEPTION}",
            item.path,
        )
        for item in failures(items)
        if not exceptions.covers(SHELL, item.path)
    )
    over_limit = FrozenList(
        Reported(
            SHELL,
            f"{item.role} `{item.name}` makes {item.decisions} decisions (limit {LIMIT}){MOVE}",
            item.path,
            item.line,
        )
        for item in complex_functions(items)
        if not exceptions.covers(SHELL, item.path)
    )
    return unmeasured + over_limit


def excessive_share(items: Sequence[Function]) -> bool:
    total = decisions(items)
    return total >= FLOOR and decisions(shell_functions(items)) > SHARE * total


def share_findings(
    items: Sequence[Function], exceptions: Exceptions, manifest: str
) -> FrozenList[Reported]:
    total = decisions(items)
    shell = decisions(shell_functions(items))
    return FrozenList(
        (
            Reported(
                SHELL_SHARE,
                f"{SHARED} {shell} of {total} decisions (limit {SHARE:.0%}){MOVE}",
                manifest,
            ),
        )
        if excessive_share(items) and not exceptions.covers(SHELL, manifest)
        else ()
    )


def shell_files(items: Sequence[Function]) -> FrozenList[str]:
    core = FrozenOrderedSet(item.path for item in items if not item.in_shell)
    return FrozenList(
        dict.fromkeys(
            item.path
            for item in items
            if item.in_shell and item.path not in core
        )
    )


def exclusions(
    listed: Sequence[str] | Malformed | None,
) -> FrozenList[str] | None:
    if listed is None:
        return FrozenList()
    if isinstance(listed, Malformed):
        return None
    return FrozenList(listed)


def passing(items: Sequence[Function]) -> str:
    if not shell_functions(items):
        return "no shell"
    shell = decisions(shell_functions(items))
    return f"shell makes {shell} of {decisions(items)} decisions"


@dataclass(frozen=True, slots=True)
class Measured:
    metadata: MetadataPayload | Malformed | None
    measures: str | None
    records: Records = field(default_factory=FrozenOrderedDict)

    def read(self) -> bool:
        return self.metadata is not None and self.measures is not None


def measures_of(measured: Measured) -> FrozenList[Function | Failure]:
    return records(
        measured.measures or "",
        metadata_of(measured.metadata),
        measured.records,
    )


def share_run(measured: Measured, exceptions: Exceptions) -> Outcome:
    items = measures_of(measured)
    measured_functions = functions(items)
    return reported(
        share_findings(measured_functions, exceptions, CARGO),
        rust_stale(measured, exceptions, items, share=True),
        passing(measured_functions),
    )


def rust_stale(
    measured: Measured,
    exceptions: Exceptions,
    items: Sequence[Function | Failure],
    *,
    share: bool,
) -> FrozenList[Issue]:
    if failures(items) or not measured.read():
        return FrozenList()
    entries = FrozenList(
        entry
        for entry in exceptions.entries
        if entry.rule == SHELL and matches(CARGO, entry.path) == share
    )
    found = FrozenList(
        Finding(item.path, SHELL) for item in complex_functions(items)
    )
    if share and excessive_share(functions(items)):
        found += (Finding(CARGO, SHELL),)
    return stale_issues(entries, found)


def run(measured: Measured, exceptions: Exceptions, files: str) -> Outcome:
    items = measures_of(measured)
    return replace(
        reported(
            findings(items, exceptions),
            rust_stale(measured, exceptions, items, share=False),
            passing(functions(items)),
        ),
        writes=FrozenOrderedDict({
            files: json.dumps(shell_files(functions(items)))
        }),
    )


def manifest_stale(
    items: Sequence[Function | Failure],
    exceptions: Exceptions,
    manifest: str,
    *,
    share: bool,
) -> FrozenList[Issue]:
    entries = FrozenList(
        entry
        for entry in exceptions.entries
        if entry.rule == SHELL and entry.covers(SHELL, manifest) == share
    )
    if not entries:
        return FrozenList()
    found = FrozenList(
        Finding(item.path, SHELL) for item in complex_functions(items)
    )
    unchecked = FrozenList(item.path for item in failures(items))
    if share:
        if unchecked:
            unchecked += (manifest,)
        if excessive_share(functions(items)):
            found += (Finding(manifest, SHELL),)
    return stale_issues(entries, found, unchecked)


def manifest_share_run(
    items: Sequence[Function | Failure], exceptions: Exceptions, manifest: str
) -> Outcome:
    measured = functions(items)
    return reported(
        share_findings(measured, exceptions, manifest),
        manifest_stale(items, exceptions, manifest, share=True),
        passing(measured),
    )


def manifest_run(
    items: Sequence[Function | Failure], exceptions: Exceptions, manifest: str
) -> Outcome:
    return reported(
        findings(items, exceptions),
        manifest_stale(items, exceptions, manifest, share=False),
        passing(functions(items)),
    )


def typescript_share_run(
    measures: str, exceptions: Exceptions, known: Records
) -> Outcome:
    return manifest_share_run(
        typescript_records(measures, known), exceptions, PACKAGE
    )


def typescript_run(
    measures: str, exceptions: Exceptions, known: Records
) -> Outcome:
    return manifest_run(
        typescript_records(measures, known), exceptions, PACKAGE
    )


def python_share_run(
    pyproject: Pyproject | Malformed | None,
    sources: Mapping[str, str],
    exceptions: Exceptions,
) -> Outcome:
    return manifest_share_run(
        python_records(pyproject, sources), exceptions, PYPROJECT
    )


def python_run(
    pyproject: Pyproject | Malformed | None,
    sources: Mapping[str, str],
    exceptions: Exceptions,
) -> Outcome:
    return manifest_run(
        python_records(pyproject, sources), exceptions, PYPROJECT
    )
