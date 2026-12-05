lazy from collections.abc import Mapping, Sequence

from ordered.types import FrozenList

from checks.rules.python import decisions as python_decisions
from checks.rules.python.purity import core_modules, in_shell
from checks.rules.repository.rust_shell import (
    Failure,
    Function,
    Role,
    manifest_run,
    manifest_share_run,
)
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.schema import Malformed
lazy from checks.base.values import Outcome
lazy from checks.rules.python.pyproject import Pyproject

PYPROJECT = "pyproject.toml"
PYTHON_MEASURE = "make the file parse as Python"


def item(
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


def records(
    pyproject: Pyproject | Malformed | None, sources: Mapping[str, str]
) -> FrozenList[Function | Failure]:
    cores = core_modules(pyproject)
    return FrozenList(
        item(record, cores) for record in python_decisions.records(sources)
    )


def share_run(
    pyproject: Pyproject | Malformed | None,
    sources: Mapping[str, str],
    exceptions: Exceptions,
) -> Outcome:
    return manifest_share_run(
        records(pyproject, sources), exceptions, PYPROJECT
    )


def run(
    pyproject: Pyproject | Malformed | None,
    sources: Mapping[str, str],
    exceptions: Exceptions,
) -> Outcome:
    return manifest_run(records(pyproject, sources), exceptions, PYPROJECT)
