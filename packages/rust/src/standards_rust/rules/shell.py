import json
from dataclasses import dataclass, field, replace
from typing import Final, final
lazy from collections.abc import Mapping, Sequence

from checks.base.schema import (
    InvalidInputError,
    Malformed,
    Records,
    Schema,
    Wanted,
    accepted,
)
from checks.base.stale import reported
from checks.rules.repository.shell import (
    Failure,
    Function,
    Role,
    failures,
    findings,
    functions,
    manifest_stale,
    passing,
    share_findings,
    shell_files,
)
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet
lazy from checks.base.exceptions import Exceptions, Issue
lazy from checks.base.values import Outcome

from standards_rust.rules.cargo import (
    CargoMetadata,
    CargoPackage,
    MetadataPayload,
    metadata_of,
    relative,
    source_of,
)

MEASURED_KINDS: Final = FrozenOrderedSet((
    "bin",
    "lib",
    "rlib",
    "dylib",
    "cdylib",
    "staticlib",
    "proc-macro",
))


CARGO: Final = "Cargo.toml"


RUST_MEASURE: Final = (
    "make the file parse as Rust so rust-decisions measures it"
)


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


@final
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


DECISION_RECORD: Final[Schema[DecisionRecord]] = Schema("DecisionRecord")


def measured(
    record: DecisionRecord, roots: Mapping[str, bool], root: str
) -> Function | Failure:
    path = relative(record.path, root)
    match record:
        case DecisionRecord(error=str() as error):
            return Failure(path, error, RUST_MEASURE)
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


@final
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
    return manifest_stale(items, exceptions, CARGO, share=share)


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
