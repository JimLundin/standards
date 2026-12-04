lazy from collections.abc import Callable, Sequence

from ordered.types import FrozenOrderedDict

from checks.base.exceptions import (
    EXCEPTION_DOCUMENT,
    SLOP_DEFINITION,
    ExceptionDocument,
    SlopDefinition,
)
from checks.base.package_json import PACKAGE_MANIFEST, PackageManifest
from checks.base.schema import JSON_TABLE, JSONC_TABLE, JsonValue
from checks.base.values import required
from checks.rules.python.pyproject import PYPROJECT, Pyproject
from checks.rules.python.slop import AST_GREP_RECORD, AstGrepRecord
from checks.rules.repository.drift import TSCONFIG
from checks.rules.repository.run_steps import STEP_FILE, StepFile
from checks.rules.repository.rust_shell import DECISION_RECORD, DecisionRecord
from checks.rules.repository.tool_config import STRYKER_FIELDS, StrykerFields
from checks.rules.repository.workflows import ACTIONLINT_ERROR, ActionlintError
from checks.rules.rust.cargo import (
    ARTIFACT,
    CARGO_RECORD,
    COMPILER_MESSAGE,
    Artifact,
    CargoRecord,
    CompilerMessage,
)
from checks.rules.rust.clippy import CLIPPY, ClippyPayload
from checks.rules.rust.rust_config import (
    CARGO_CONFIG,
    CARGO_MANIFEST,
    MUTANTS_CONFIG,
    NEXTEST_CONFIG,
    CargoConfig,
    CargoManifest,
    MutantsConfig,
    NextestConfig,
)
from checks.rules.rust.rustdoc import (
    BOUND_PAYLOAD,
    OBJECT_PAYLOAD,
    RUSTDOC_ENVELOPE,
    RUSTDOC_PAYLOAD,
    BoundPayload,
    ObjectPayload,
    RustdocEnvelope,
    RustdocPayload,
)
from checks.rules.typescript.knip import KNIP_FIELDS, KnipFields
from checks.rules.typescript.typescript_config import (
    OXLINT_INSPECTION,
    OXLINT_SETTINGS,
    OxlintConfig,
    OxlintInspection,
    TsConfig,
)
from checks.rules.typescript.typescript_measure import MEASUREMENT, Measurement
from checks.runtime.decoder import (
    decode_data,
    decode_json,
    decode_jsonc,
    decode_toml,
    decode_yaml,
)
lazy from checks.base.schema import Malformed, Records, Schema, Wanted

type Decode = Callable[[str, type[object]], object]


def declared[T](schema: Schema[T], kind: type[T]) -> tuple[str, type[object]]:
    return schema.name, kind


KINDS: FrozenOrderedDict[str, type[object]] = FrozenOrderedDict((
    declared(ACTIONLINT_ERROR, ActionlintError),
    declared(ARTIFACT, Artifact),
    declared(AST_GREP_RECORD, AstGrepRecord),
    declared(BOUND_PAYLOAD, BoundPayload),
    declared(CARGO_CONFIG, CargoConfig),
    declared(CARGO_MANIFEST, CargoManifest),
    declared(CARGO_RECORD, CargoRecord),
    declared(CLIPPY, ClippyPayload),
    declared(COMPILER_MESSAGE, CompilerMessage),
    declared(DECISION_RECORD, DecisionRecord),
    declared(EXCEPTION_DOCUMENT, ExceptionDocument),
    declared(JSON_TABLE, dict[str, JsonValue]),
    declared(JSONC_TABLE, dict[str, JsonValue]),
    declared(KNIP_FIELDS, KnipFields),
    declared(MEASUREMENT, Measurement),
    declared(MUTANTS_CONFIG, MutantsConfig),
    declared(NEXTEST_CONFIG, NextestConfig),
    declared(OBJECT_PAYLOAD, ObjectPayload),
    declared(OXLINT_INSPECTION, OxlintInspection),
    declared(OXLINT_SETTINGS, OxlintConfig),
    declared(PACKAGE_MANIFEST, PackageManifest),
    declared(PYPROJECT, Pyproject),
    declared(RUSTDOC_ENVELOPE, RustdocEnvelope),
    declared(RUSTDOC_PAYLOAD, RustdocPayload),
    declared(SLOP_DEFINITION, SlopDefinition),
    declared(STEP_FILE, StepFile),
    declared(STRYKER_FIELDS, StrykerFields),
    declared(TSCONFIG, TsConfig),
))
FORMS: FrozenOrderedDict[str, Decode] = FrozenOrderedDict({
    "json": decode_json,
    "jsonc": decode_jsonc,
    "toml": decode_toml,
    "yaml": decode_yaml,
    "data": decode_data,
})


def decode(wanted: Wanted) -> object:
    form = required(FORMS, wanted.schema.form)
    return form(wanted.text, required(KINDS, wanted.schema.name))


def decoded(wanted: Sequence[Wanted], held: Records) -> Records:
    return held | FrozenOrderedDict(
        (item, decode(item)) for item in wanted if item not in held
    )


def known(wanted: Sequence[Wanted]) -> Records:
    return decoded(wanted, FrozenOrderedDict())


def staged(
    want: Callable[[Records], Sequence[Wanted]], held: Records | None = None
) -> Records:
    before = held if held is not None else FrozenOrderedDict[Wanted, object]()
    found = decoded(want(before), before)
    if len(found) == len(before):
        return before
    return staged(want, found)


def optional[T](
    decode: Callable[[str, type[T]], T | Malformed],
    text: str | None,
    schema: type[T],
) -> T | Malformed | None:
    return decode(text, schema) if text is not None else None
