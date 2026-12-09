from typing import Final

from checks.rules.repository.shell import (
    Failure,
    Function,
    Role,
    manifest_run,
    manifest_share_run,
)
from ordered.types import FrozenList
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.schema import Records
lazy from checks.base.values import Outcome

from standards_typescript.rules import typescript_measure
from standards_typescript.rules.typescript_layers import OUTER_LAYERS, Layer

PACKAGE: Final = "package.json"

TYPESCRIPT_MEASURE: Final = "make the file part of the TypeScript project so typescript-measure measures it"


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
