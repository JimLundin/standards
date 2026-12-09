from typing import Final
lazy from collections.abc import Callable, Sequence

from ordered.types import FrozenOrderedDict

from checks.base.ast_grep import (
    AST_GREP_RECORD,
    ITEM_RECORD,
    AstGrepRecord,
    ItemRecord,
)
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
    decode_data,
    decode_json,
    decode_jsonc,
    decode_toml,
    decode_yaml,
)
lazy from checks.base.schema import Records, Schema, Wanted

type Decode = Callable[[str, type[object]], object]
type Kinds = FrozenOrderedDict[str, type[object]]


def declared[T](schema: Schema[T], kind: type[T]) -> tuple[str, type[object]]:
    return schema.name, kind


KINDS: Final[Kinds] = FrozenOrderedDict((
    declared(ACTIONLINT_ERROR, ActionlintError),
    declared(AST_GREP_RECORD, AstGrepRecord),
    declared(EXCEPTION_DOCUMENT, ExceptionDocument),
    declared(ITEM_RECORD, ItemRecord),
    declared(JSON_TABLE, dict[str, JsonValue]),
    declared(JSONC_TABLE, dict[str, JsonValue]),
    declared(RULE_DEFINITION, RuleDefinition),
    declared(STEP_FILE, StepFile),
))
FORMS: Final[FrozenOrderedDict[str, Decode]] = FrozenOrderedDict({
    "json": decode_json,
    "jsonc": decode_jsonc,
    "toml": decode_toml,
    "yaml": decode_yaml,
    "data": decode_data,
})


def decode(kinds: Kinds, wanted: Wanted) -> object:
    form = required(FORMS, wanted.schema.form)
    return form(wanted.text, required(kinds, wanted.schema.name))


def decoded(kinds: Kinds, wanted: Sequence[Wanted], held: Records) -> Records:
    return held | FrozenOrderedDict(
        (item, decode(kinds, item)) for item in wanted if item not in held
    )


def known(kinds: Kinds, wanted: Sequence[Wanted]) -> Records:
    return decoded(kinds, wanted, FrozenOrderedDict())


def staged(
    kinds: Kinds,
    want: Callable[[Records], Sequence[Wanted]],
    held: Records | None = None,
) -> Records:
    before = held if held is not None else FrozenOrderedDict[Wanted, object]()
    found = decoded(kinds, want(before), before)
    if len(found) == len(before):
        return before
    return staged(kinds, want, found)
