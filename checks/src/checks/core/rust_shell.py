import json
from dataclasses import dataclass, replace
lazy from collections.abc import Mapping, Sequence

from ordered import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.core.cargo import (
    CargoMetadata,
    CargoPackage,
    read_metadata,
    relative,
    source_of,
)
from checks.core.decoding import DecodeError, decode_json
from checks.core.exceptions import EXCEPTIONS, SHELL, Exceptions, exceptions_in
from checks.core.values import (
    Inputs,
    Outcome,
    Request,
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
COMPLEX = "the shell function"
SHARED = "the shell makes"
MOVE = (
    "; fix: move the decisions into pure functions of the core and call them"
    " from the shell, or, if it can't apply, a `shell` exception with its"
    " reason"
)
UNMEASURED = "cannot be measured"
MEASURE = (
    "fix: make the file parse as Rust so rust-decisions measures it, or, if it"
    " can't apply, a `shell` exception with its reason"
)


@dataclass(frozen=True, slots=True)
class Function:
    path: str
    line: int
    name: str
    decisions: int
    in_shell: bool


@dataclass(frozen=True, slots=True)
class Failure:
    path: str
    error: str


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


class MissingMeasurementsError(DecodeError):
    def __init__(self, path: str) -> None:
        super().__init__(
            f"rust-decisions record for {path} lacks function measurements"
        )


def measured(
    line: str, roots: Mapping[str, bool], root: str
) -> Function | Failure:
    record = decode_json(line, DecisionRecord)
    path = relative(record.path, root)
    if record.error is not None:
        return Failure(path, record.error)
    if (
        record.line is None
        or record.function is None
        or record.decisions is None
    ):
        raise MissingMeasurementsError(path)
    return Function(
        path,
        record.line,
        record.function,
        record.decisions,
        roots.get(record.root, False),
    )


def records(
    lines: Sequence[str], metadata: CargoMetadata
) -> FrozenList[Function | Failure]:
    roots = targets(metadata)
    root = metadata.root
    found = (
        measured(line, roots, root)
        for line in lines
        if line.strip() and not line.startswith("warning: ")
    )
    return FrozenList(dict.fromkeys(found))


def functions(items: Sequence[Function | Failure]) -> FrozenList[Function]:
    return FrozenList(item for item in items if isinstance(item, Function))


def failures(items: Sequence[Function | Failure]) -> FrozenList[Failure]:
    return FrozenList(item for item in items if isinstance(item, Failure))


def shell_functions(items: Sequence[Function]) -> FrozenList[Function]:
    return FrozenList(item for item in items if item.in_shell)


def decisions(items: Sequence[Function]) -> int:
    return sum(item.decisions for item in items)


def findings(
    items: Sequence[Function | Failure], exceptions: Exceptions
) -> FrozenList[str]:
    unmeasured = FrozenList(
        f"{item.path}: {UNMEASURED}: {item.error}; {MEASURE}"
        for item in failures(items)
        if not exceptions.covers(SHELL, item.path)
    )
    complex_functions = FrozenList(
        f"{item.path}:{item.line}: {COMPLEX} `{item.name}` makes {item.decisions} decisions (limit {LIMIT}){MOVE}"
        for item in shell_functions(functions(items))
        if item.decisions > LIMIT and not exceptions.covers(SHELL, item.path)
    )
    return unmeasured + complex_functions


def share_findings(
    items: Sequence[Function], exceptions: Exceptions
) -> FrozenList[str]:
    total = decisions(items)
    shell = decisions(shell_functions(items))
    return FrozenList(
        (
            f"Cargo.toml: {SHARED} {shell} of {total} decisions (limit {SHARE:.0%}){MOVE}",
        )
        if total >= FLOOR
        and shell > SHARE * total
        and not exceptions.covers(SHELL, "Cargo.toml")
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
    return Request(FrozenList((metadata,)))


def roots(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    (path,) = operands(arguments)
    metadata = read_metadata(inputs.texts.get(path))
    return Outcome(FrozenList((json.dumps(FrozenList(targets(metadata))),)))


def request(arguments: Sequence[str], _inputs: Inputs) -> Request:
    return Request(FrozenList((EXCEPTIONS, *arguments[:2])))


def measures_of(
    arguments: Sequence[str], inputs: Inputs
) -> FrozenList[Function | Failure]:
    metadata, measures, *_ = arguments
    return records(
        FrozenList(text(inputs.texts, measures).splitlines()),
        read_metadata(inputs.texts.get(metadata)),
    )


def share_run(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    measured_functions = functions(measures_of(arguments, inputs))
    return summarized(
        share_findings(measured_functions, exceptions_in(inputs)),
        passing(measured_functions),
    )


def run(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    _, _, files = arguments
    items = measures_of(arguments, inputs)
    issues = findings(items, exceptions_in(inputs))
    measured_functions = functions(items)
    return replace(
        summarized(issues, passing(measured_functions)),
        writes=FrozenOrderedDict({
            files: json.dumps(FrozenList(shell_files(measured_functions)))
        }),
    )
