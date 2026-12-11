from typing import Final, Literal, Protocol, TypedDict, assert_never
lazy from collections.abc import Callable, Mapping, Sequence

from std.collections import FrozenOrderedDict
from std.decode import Recoverable, decode_json, decode_toml
from std.result import Err, Result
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
from checks.runtime.decoder import Reader, decode_data, decode_yaml
lazy from checks.base.schema import Records, Schema, Wanted

type Form = Literal["json", "toml", "yaml", "data"]
type Decode[T] = Callable[[str], Result[T, Malformed]]
type Decoders = FrozenOrderedDict[str, Decode[object]]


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


def reader(form: Form) -> Reader:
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


def unchanged[T](payload: T) -> T:
    return payload


def payload[P, T](
    form: Form, *, payload: type[P], into: Callable[[P], T]
) -> Decode[T]:
    read = reader(form)

    def decode(text: str) -> Result[T, Malformed]:
        return read(text, schema=payload) >> into

    return decode


def declared[T](
    schema: Schema[T], *, decode: Decode[T]
) -> tuple[str, Decode[object]]:
    return schema.name, decode


DECODERS: Final[Decoders] = FrozenOrderedDict((
    declared(
        ACTIONLINT_ERROR,
        decode=payload("json", payload=ActionlintError, into=unchanged),
    ),
    declared(
        AST_GREP_RECORD,
        decode=payload("json", payload=AstGrepRecord, into=unchanged),
    ),
    declared(
        ITEM_RECORD, decode=payload("json", payload=ItemRecord, into=unchanged)
    ),
    declared(
        EXCEPTION_DOCUMENT,
        decode=payload("toml", payload=ExceptionDocument, into=unchanged),
    ),
    declared(
        JSON_TABLE,
        decode=payload("json", payload=dict[str, JsonValue], into=unchanged),
    ),
    declared(
        RULE_DEFINITION,
        decode=payload("yaml", payload=RuleDefinition, into=unchanged),
    ),
    declared(
        STEP_FILE, decode=payload("yaml", payload=StepFile, into=unchanged)
    ),
))


def decode(decoders: Decoders, *, wanted: Wanted) -> object:
    match decoders.get(wanted.schema.name):
        case None:
            return Err(
                error=Malformed(
                    message=f"no schema is declared for {wanted.schema.name}"
                )
            )
        case found:
            return found(wanted.text)


def decoded(
    decoders: Decoders, *, wanted: Sequence[Wanted], held: Records
) -> Records:
    return held | FrozenOrderedDict(
        (item, decode(decoders, wanted=item))
        for item in wanted
        if item not in held
    )


def known(decoders: Decoders, *, wanted: Sequence[Wanted]) -> Records:
    return decoded(decoders, wanted=wanted, held=FrozenOrderedDict())


def staged(
    decoders: Decoders, *, want: Want, held: Records | None = None
) -> Records:
    before = held if held is not None else FrozenOrderedDict[Wanted, object]()
    found = decoded(decoders, wanted=want(records=before), held=before)
    if len(found) == len(before):
        return before
    return staged(decoders, want=want, held=found)
