from typing import Final, Protocol, TypedDict, assert_never
lazy from collections.abc import Mapping, Sequence

from std.collections import FrozenOrderedDict
from std.decode import Recoverable, decode_json, decode_toml
from std.result import Err
from std.schema import JsonValue, Malformed, TomlValue

from checks.base.ast_grep import (
    AST_GREP_RECORD,
    ITEM_RECORD,
    AstGrepRecord,
    ItemRecord,
)
from checks.base.exceptions import (
    EXCEPTION_DOCUMENT,
    RULE_DEFINITION,
    RuleDefinition,
)
from checks.base.package_json import PackageStandards, WorkspacePackages
from checks.base.schema import JSON_TABLE
from checks.rules.repository.run_steps import STEP_FILE, StepFile
from checks.rules.repository.workflows import ACTIONLINT_ERROR, ActionlintError
from checks.runtime.decoder import Decode, decode_data, decode_yaml
lazy from checks.base.schema import Form, Records, Schema, Wanted

type Kinds = FrozenOrderedDict[str, type[object]]


class ExceptionFields(TypedDict, total=False, extra_items=TomlValue):
    path: Recoverable[str]
    rule: Recoverable[str]
    reason: Recoverable[str]
    names: Recoverable[Sequence[str]]
    binaries: Recoverable[Sequence[str]]
    dependencies: Recoverable[Sequence[str]]


class ExceptionDocument(TypedDict, total=False, extra_items=TomlValue):
    exception: Sequence[Recoverable[ExceptionFields]]


class PartFields(TypedDict, total=False, extra_items=TomlValue):
    language: Recoverable[str]
    path: Recoverable[str]
    checks: Recoverable[Sequence[str]]


class PartDocument(TypedDict, total=False, extra_items=TomlValue):
    part: Sequence[Recoverable[PartFields]]


class CommandCheckFields(TypedDict, total=False, extra_items=TomlValue):
    name: Recoverable[str]
    command: Recoverable[Sequence[str]]
    tools: Recoverable[Sequence[str]]
    owns: Recoverable[Sequence[str]]
    reads: Recoverable[Sequence[str]]
    paths: Recoverable[Sequence[str]]
    packages: Recoverable[Sequence[str]]


class EndToEndFields(TypedDict, total=False, extra_items=TomlValue):
    path: Recoverable[str]


class ChecksDocument(TypedDict, total=False, extra_items=TomlValue):
    check: Sequence[Recoverable[CommandCheckFields]]
    e2e: Sequence[Recoverable[EndToEndFields]]
    generated: Recoverable[str]


class PackageManifest(TypedDict, total=False, extra_items=JsonValue):
    name: Recoverable[str]
    standards: Recoverable[PackageStandards]
    version: str
    workspaces: Sequence[str] | WorkspacePackages
    imports: Recoverable[Mapping[str, JsonValue]]
    dependencies: Recoverable[Mapping[str, JsonValue]]
    devDependencies: Recoverable[Mapping[str, JsonValue]]


class Want(Protocol):
    def __call__(self, *, records: Records) -> Sequence[Wanted]: ...


def declared[T](
    schema: Schema[T], *, kind: type[T]
) -> tuple[str, type[object]]:
    return schema.name, kind


KINDS: Final[Kinds] = FrozenOrderedDict((
    declared(ACTIONLINT_ERROR, kind=ActionlintError),
    declared(AST_GREP_RECORD, kind=AstGrepRecord),
    declared(ITEM_RECORD, kind=ItemRecord),
    declared(EXCEPTION_DOCUMENT, kind=ExceptionDocument),
    declared(JSON_TABLE, kind=dict[str, JsonValue]),
    declared(RULE_DEFINITION, kind=RuleDefinition),
    declared(STEP_FILE, kind=StepFile),
))


def decoder(form: Form) -> Decode:
    match form:
        case "json":
            return decode_json
        case "toml":
            return decode_toml
        case "yaml":
            return decode_yaml
        case "data":
            return decode_data
        case _:
            assert_never(form)


def decode(kinds: Kinds, *, wanted: Wanted) -> object:
    match kinds.get(wanted.schema.name):
        case None:
            return Err(
                error=Malformed(
                    message=f"no schema is declared for {wanted.schema.name}"
                )
            )
        case kind:
            return decoder(wanted.schema.form)(wanted.text, schema=kind)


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
