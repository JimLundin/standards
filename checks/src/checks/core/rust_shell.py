import json
from dataclasses import dataclass, replace
from enum import StrEnum
lazy from collections.abc import Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.core import typescript_measure
from checks.core.cargo import (
    CargoMetadata,
    CargoPackage,
    metadata_at,
    metadata_document,
    relative,
    source_of,
)
from checks.core.exceptions import (
    EXCEPTIONS,
    EXCEPTIONS_FILE,
    SHELL,
    Exceptions,
    exceptions_in,
)
from checks.core.stale import Finding, stale_issues
from checks.core.typescript_layers import OUTER_LAYERS, Layer
from checks.core.values import (
    Inputs,
    InvalidInputError,
    Outcome,
    Records,
    Request,
    Schema,
    Wanted,
    accepted,
    matches,
    operands,
    summarized,
    text,
)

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
SHARED = "the shell makes"
MOVE = (
    "; fix: move the decisions into pure functions of the core and call them"
    " from the shell, or, if it can't apply, a `shell` exception with its"
    " reason"
)
UNMEASURED = "cannot be measured"
RUST_MEASURE = "make the file parse as Rust so rust-decisions measures it"
TYPESCRIPT_MEASURE = "make the file part of the TypeScript project so typescript-measure measures it"
MEASURE_EXCEPTION = "or, if it can't apply, a `shell` exception with its reason"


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


DECISION_RECORD: Schema[DecisionRecord] = Schema("DecisionRecord")


class MissingMeasurementsError(InvalidInputError):
    def __init__(self, path: str) -> None:
        super().__init__(
            f"rust-decisions record for {path} lacks function measurements"
        )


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


def measurements(lines: Sequence[str]) -> FrozenList[str]:
    return FrozenList(
        line
        for line in lines
        if line.strip() and not line.startswith("warning: ")
    )


def records(
    lines: Sequence[str], metadata: CargoMetadata, known: Records
) -> FrozenList[Function | Failure]:
    roots = targets(metadata)
    root = metadata.root
    found = (
        measured(accepted(known, DECISION_RECORD, line), roots, root)
        for line in measurements(lines)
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
) -> FrozenList[str]:
    unmeasured = FrozenList(
        f"{item.path}: {UNMEASURED}: {item.error}; fix: {item.fix}, {MEASURE_EXCEPTION}"
        for item in failures(items)
        if not exceptions.covers(SHELL, item.path)
    )
    over_limit = FrozenList(
        f"{item.path}:{item.line}: {item.role} `{item.name}` makes {item.decisions} decisions (limit {LIMIT}){MOVE}"
        for item in complex_functions(items)
        if not exceptions.covers(SHELL, item.path)
    )
    return unmeasured + over_limit


def excessive_share(items: Sequence[Function]) -> bool:
    total = decisions(items)
    return total >= FLOOR and decisions(shell_functions(items)) > SHARE * total


def share_findings(
    items: Sequence[Function], exceptions: Exceptions, manifest: str
) -> FrozenList[str]:
    total = decisions(items)
    shell = decisions(shell_functions(items))
    return FrozenList(
        (
            f"{manifest}: {SHARED} {shell} of {total} decisions (limit {SHARE:.0%}){MOVE}",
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


def passing(items: Sequence[Function]) -> str:
    if not shell_functions(items):
        return "no shell"
    shell = decisions(shell_functions(items))
    return f"shell makes {shell} of {decisions(items)} decisions"


def roots_request(arguments: Sequence[str], _inputs: Inputs) -> Request:
    (metadata,) = operands(arguments)
    return Request(
        FrozenList((metadata,)),
        documents=FrozenList((metadata_document(metadata),)),
    )


def roots(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    (path,) = operands(arguments)
    metadata = metadata_at(inputs, path)
    return Outcome(FrozenList((json.dumps(FrozenList(targets(metadata))),)))


def request(arguments: Sequence[str], inputs: Inputs) -> Request:
    metadata, measures, *_ = arguments
    return Request(
        FrozenList((EXCEPTIONS, metadata, measures)),
        documents=FrozenList((EXCEPTIONS_FILE, metadata_document(metadata))),
        wanted=FrozenList(
            Wanted(DECISION_RECORD, line)
            for line in measurements(text(inputs.texts, measures).splitlines())
        ),
    )


def measures_of(
    arguments: Sequence[str], inputs: Inputs
) -> FrozenList[Function | Failure]:
    metadata, measures, *_ = arguments
    return records(
        FrozenList(text(inputs.texts, measures).splitlines()),
        metadata_at(inputs, metadata),
        inputs.records,
    )


def share_run(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    items = measures_of(arguments, inputs)
    measured_functions = functions(items)
    return summarized(
        share_findings(measured_functions, exceptions_in(inputs), CARGO)
        + rust_stale(arguments, inputs, items, share=True),
        passing(measured_functions),
    )


def rust_stale(
    arguments: Sequence[str],
    inputs: Inputs,
    items: Sequence[Function | Failure],
    *,
    share: bool,
) -> FrozenList[str]:
    metadata, measures, *_ = arguments
    if (
        failures(items)
        or metadata not in inputs.texts
        or measures not in inputs.texts
    ):
        return FrozenList()
    entries = FrozenList(
        entry
        for entry in exceptions_in(inputs).entries
        if entry.rule == SHELL and matches(CARGO, entry.path) == share
    )
    found = FrozenList(
        Finding(item.path, SHELL) for item in complex_functions(items)
    )
    if share and excessive_share(functions(items)):
        found += (Finding(CARGO, SHELL),)
    return FrozenList(
        f"{issue.path}: {issue.message}"
        for issue in stale_issues(entries, found)
    )


def run(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    _, _, files = arguments
    items = measures_of(arguments, inputs)
    return replace(
        summarized(
            findings(items, exceptions_in(inputs))
            + rust_stale(arguments, inputs, items, share=False),
            passing(functions(items)),
        ),
        writes=FrozenOrderedDict({
            files: json.dumps(shell_files(functions(items)))
        }),
    )


def typescript_measures(
    arguments: Sequence[str], inputs: Inputs
) -> FrozenList[Function | Failure]:
    (measures,) = operands(arguments)
    return typescript_records(text(inputs.texts, measures), inputs.records)


def typescript_request(arguments: Sequence[str], inputs: Inputs) -> Request:
    return Request(
        FrozenList((EXCEPTIONS, *operands(arguments))),
        documents=FrozenList((EXCEPTIONS_FILE,)),
        wanted=FrozenList(
            line
            for measures in operands(arguments)
            for line in typescript_measure.wanted(text(inputs.texts, measures))
        ),
    )


def typescript_stale(
    items: Sequence[Function | Failure], exceptions: Exceptions, *, share: bool
) -> FrozenList[str]:
    entries = FrozenList(
        entry
        for entry in exceptions.entries
        if entry.rule == SHELL and entry.covers(SHELL, PACKAGE) == share
    )
    if not entries:
        return FrozenList()
    found = FrozenList(
        Finding(item.path, SHELL) for item in complex_functions(items)
    )
    unchecked = FrozenList(item.path for item in failures(items))
    if share:
        if unchecked:
            unchecked += (PACKAGE,)
        if excessive_share(functions(items)):
            found += (Finding(PACKAGE, SHELL),)
    return FrozenList(
        f"{issue.path}: {issue.message}"
        for issue in stale_issues(entries, found, unchecked)
    )


def typescript_share_run(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    items = typescript_measures(arguments, inputs)
    exceptions = exceptions_in(inputs)
    measured = functions(items)
    return summarized(
        share_findings(measured, exceptions, PACKAGE)
        + typescript_stale(items, exceptions, share=True),
        passing(measured),
    )


def typescript_run(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    items = typescript_measures(arguments, inputs)
    exceptions = exceptions_in(inputs)
    return summarized(
        findings(items, exceptions)
        + typescript_stale(items, exceptions, share=False),
        passing(functions(items)),
    )
