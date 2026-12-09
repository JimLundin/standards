from typing import Final
lazy from collections.abc import Mapping, Sequence

from checks.rules.repository.shell import (
    Failure,
    Function,
    Role,
    manifest_run,
    manifest_share_run,
)
from ordered.types import FrozenList
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.schema import Malformed
lazy from checks.base.values import Outcome

from standards_python.rules import decisions as python_decisions
from standards_python.rules.purity import core_modules, in_shell
lazy from standards_python.rules.pyproject import Pyproject

PYPROJECT: Final = "pyproject.toml"
PYTHON_MEASURE: Final = "make the file parse as Python"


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
