from typing import Final, Protocol
lazy from collections.abc import Sequence

from standards_runtime.collections import FrozenOrderedDict

from checks.base.ast_grep import AST_GREP_RECORD, AstGrepRecord
from checks.base.exceptions import (
    EXCEPTION_DOCUMENT,
    RULE_DEFINITION,
    ExceptionDocument,
    RuleDefinition,
)
from checks.base.schema import JSON_TABLE, JSONC_TABLE, JsonValue
from checks.base.values import required
from checks.rules.repository.run_steps import STEP_FILE, StepFile
from checks.rules.repository.workflows import ACTIONLINT_ERROR, ActionlintError
from checks.runtime.decoder import (
    Decode,
    decode_data,
    decode_json,
    decode_jsonc,
    decode_toml,
    decode_yaml,
)
lazy from checks.base.schema import Records, Schema, Wanted

type Kinds = FrozenOrderedDict[str, type[object]]


class Want(Protocol):
    def __call__(self, *, records: Records) -> Sequence[Wanted]: ...


def declared[T](
    schema: Schema[T], *, kind: type[T]
) -> tuple[str, type[object]]:
    return schema.name, kind


KINDS: Final[Kinds] = FrozenOrderedDict((
    declared(ACTIONLINT_ERROR, kind=ActionlintError),
    declared(AST_GREP_RECORD, kind=AstGrepRecord),
    declared(EXCEPTION_DOCUMENT, kind=ExceptionDocument),
    declared(JSON_TABLE, kind=dict[str, JsonValue]),
    declared(JSONC_TABLE, kind=dict[str, JsonValue]),
    declared(RULE_DEFINITION, kind=RuleDefinition),
    declared(STEP_FILE, kind=StepFile),
))
FORMS: Final[FrozenOrderedDict[str, Decode]] = FrozenOrderedDict({
    "json": decode_json,
    "jsonc": decode_jsonc,
    "toml": decode_toml,
    "yaml": decode_yaml,
    "data": decode_data,
})


def decode(kinds: Kinds, *, wanted: Wanted) -> object:
    form = required(FORMS, key=wanted.schema.form)
    return form(wanted.text, schema=required(kinds, key=wanted.schema.name))


def decoded(
    kinds: Kinds, *, wanted: Sequence[Wanted], held: Records
) -> Records:
    return held | FrozenOrderedDict(
        (item, decode(kinds, wanted=item))
        for item in wanted
        if item not in held
    )


def known(kinds: Kinds, *, wanted: Sequence[Wanted]) -> Records:
    return decoded(kinds, wanted=wanted, held=FrozenOrderedDict())


def staged(kinds: Kinds, *, want: Want, held: Records | None = None) -> Records:
    before = held if held is not None else FrozenOrderedDict[Wanted, object]()
    found = decoded(kinds, wanted=want(records=before), held=before)
    if len(found) == len(before):
        return before
    return staged(kinds, want=want, held=found)
