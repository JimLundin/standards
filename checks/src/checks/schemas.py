from collections.abc import Sequence
from dataclasses import replace
lazy from collections.abc import Callable

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.core.cargo import (
    ARTIFACT,
    CARGO_RECORD,
    COMPILER_MESSAGE,
    METADATA,
    Artifact,
    CargoRecord,
    CompilerMessage,
    MetadataPayload,
)
from checks.core.clippy import CLIPPY, ClippyPayload
from checks.core.drift import TSCONFIG
from checks.core.exceptions import (
    EXCEPTION_DOCUMENT,
    SLOP_DEFINITION,
    ExceptionDocument,
    SlopDefinition,
)
from checks.core.knip import KNIP_FIELDS, KnipFields
from checks.core.package_json import PACKAGE_MANIFEST, PackageManifest
from checks.core.pyproject import PYPROJECT, Pyproject
from checks.core.rust_config import (
    CARGO_CONFIG,
    CARGO_MANIFEST,
    MUTANTS_CONFIG,
    NEXTEST_CONFIG,
    CargoConfig,
    CargoManifest,
    MutantsConfig,
    NextestConfig,
)
from checks.core.rust_shell import DECISION_RECORD, DecisionRecord
from checks.core.rust_test_evidence import (
    MUTANTS,
    NEXTEST_LIST,
    Mutant,
    NextestList,
)
from checks.core.rust_test_evidence import MUTATION_REPORT as CARGO_MUTANTS
from checks.core.rust_test_evidence import MutationReport as CargoMutants
from checks.core.rustdoc import (
    BOUND_PAYLOAD,
    OBJECT_PAYLOAD,
    RUSTDOC_ENVELOPE,
    RUSTDOC_PAYLOAD,
    BoundPayload,
    ObjectPayload,
    RustdocEnvelope,
    RustdocPayload,
)
from checks.core.schema import JSON_TABLE, JSONC_TABLE, STRINGS, JsonValue
from checks.core.shell_data import (
    SIDE_RECORDS,
    UNIT_RECORDS,
    SideRecord,
    UnitRecord,
)
from checks.core.slop import AST_GREP_RECORD, AstGrepRecord
from checks.core.suites import SUITE_DOCUMENT, SuiteDocument
from checks.core.tool_config import (
    MUTMUT_METADATA,
    RUFF_FINDINGS,
    STRYKER_FIELDS,
    MutmutMetadata,
    RuffFinding,
    StrykerFields,
)
from checks.core.tsgolint import (
    HEADLESS_PAYLOAD,
    MERGED_CONFIG,
    RESOLVED_CONFIG,
    HeadlessPayload,
    MergedConfig,
    ResolvedConfig,
)
from checks.core.typescript_config import (
    OXLINT_INSPECTION,
    OXLINT_SETTINGS,
    OxlintConfig,
    OxlintInspection,
    TsConfig,
)
from checks.core.typescript_layers import LAYER_MAP, Mapped
from checks.core.typescript_measure import MEASUREMENT, Measurement
from checks.core.typescript_stale import (
    KNIP_REPORT,
    LINT_REPORT,
    LINT_RULES,
    MUTATION_REPORT,
    KnipReport,
    LintReport,
    LintRule,
    MutationReport,
)
from checks.core.values import Inputs, Request, Wanted, required
from checks.core.verification import VERIFICATION_PLAN, VerificationPlan
from checks.core.workflows import ACTIONLINT_ERROR, ActionlintError
from checks.decoder import (
    decode_data,
    decode_json,
    decode_jsonc,
    decode_toml,
    decode_yaml,
)
lazy from checks.core.values import Records, Schema

type Decode = Callable[[str, type[object]], object]
type Prepare = Callable[[Sequence[str], Inputs], Request]
type Read = Callable[[FrozenList[str]], FrozenOrderedDict[str, str]]


def declared[T](schema: Schema[T], kind: type[T]) -> tuple[str, type[object]]:
    return schema.name, kind


KINDS: FrozenOrderedDict[str, type[object]] = FrozenOrderedDict((
    declared(ACTIONLINT_ERROR, ActionlintError),
    declared(ARTIFACT, Artifact),
    declared(AST_GREP_RECORD, AstGrepRecord),
    declared(BOUND_PAYLOAD, BoundPayload),
    declared(CARGO_CONFIG, CargoConfig),
    declared(CARGO_MANIFEST, CargoManifest),
    declared(CARGO_MUTANTS, CargoMutants),
    declared(CARGO_RECORD, CargoRecord),
    declared(CLIPPY, ClippyPayload),
    declared(COMPILER_MESSAGE, CompilerMessage),
    declared(DECISION_RECORD, DecisionRecord),
    declared(EXCEPTION_DOCUMENT, ExceptionDocument),
    declared(HEADLESS_PAYLOAD, HeadlessPayload),
    declared(JSON_TABLE, dict[str, JsonValue]),
    declared(JSONC_TABLE, dict[str, JsonValue]),
    declared(KNIP_FIELDS, KnipFields),
    declared(KNIP_REPORT, KnipReport),
    declared(LAYER_MAP, list[Mapped]),
    declared(LINT_REPORT, LintReport),
    declared(LINT_RULES, list[LintRule]),
    declared(MEASUREMENT, Measurement),
    declared(MERGED_CONFIG, MergedConfig),
    declared(METADATA, MetadataPayload),
    declared(MUTANTS, Sequence[Mutant]),
    declared(MUTANTS_CONFIG, MutantsConfig),
    declared(MUTATION_REPORT, MutationReport),
    declared(MUTMUT_METADATA, MutmutMetadata),
    declared(NEXTEST_CONFIG, NextestConfig),
    declared(NEXTEST_LIST, NextestList),
    declared(OBJECT_PAYLOAD, ObjectPayload),
    declared(OXLINT_INSPECTION, OxlintInspection),
    declared(OXLINT_SETTINGS, OxlintConfig),
    declared(PACKAGE_MANIFEST, PackageManifest),
    declared(PYPROJECT, Pyproject),
    declared(RESOLVED_CONFIG, ResolvedConfig),
    declared(RUFF_FINDINGS, list[RuffFinding]),
    declared(RUSTDOC_ENVELOPE, RustdocEnvelope),
    declared(RUSTDOC_PAYLOAD, RustdocPayload),
    declared(SIDE_RECORDS, list[SideRecord]),
    declared(SLOP_DEFINITION, SlopDefinition),
    declared(STRINGS, list[str]),
    declared(STRYKER_FIELDS, StrykerFields),
    declared(SUITE_DOCUMENT, SuiteDocument),
    declared(TSCONFIG, TsConfig),
    declared(UNIT_RECORDS, list[UnitRecord]),
    declared(VERIFICATION_PLAN, VerificationPlan),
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


def decoded(wanted: Sequence[Wanted], known: Records) -> Records:
    return known | FrozenOrderedDict(
        (item, decode(item)) for item in wanted if item not in known
    )


def asked(found: Request, inputs: Inputs) -> FrozenList[Wanted]:
    return FrozenList((
        *(
            Wanted(document.schema, text)
            for document in found.documents
            if (text := inputs.texts.get(document.path)) is not None
        ),
        *found.wanted,
    ))


def answered(found: Request, inputs: Inputs) -> Inputs:
    return replace(
        inputs, records=decoded(asked(found, inputs), inputs.records)
    )


def settled(
    prepare: Prepare, arguments: Sequence[str], inputs: Inputs
) -> Inputs:
    known = answered(prepare(arguments, inputs), inputs)
    if len(known.records) == len(inputs.records):
        return inputs
    return settled(prepare, arguments, known)


def gathered(
    prepare: Prepare,
    read: Read,
    arguments: Sequence[str],
    inputs: Inputs,
    attempted: FrozenOrderedSet[str],
) -> Inputs:
    found = prepare(arguments, inputs)
    fresh = FrozenList(
        path
        for path in (
            *found.paths,
            *(document.path for document in found.documents),
        )
        if path not in attempted
    )
    known = answered(found, replace(inputs, texts=inputs.texts | read(fresh)))
    if not fresh and len(known.records) == len(inputs.records):
        return inputs
    return gathered(
        prepare, read, arguments, known, attempted | FrozenOrderedSet(fresh)
    )
