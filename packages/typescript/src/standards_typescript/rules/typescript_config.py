from dataclasses import field
from typing import Final, Literal, assert_never, final
lazy from collections.abc import Iterator, Mapping, Sequence

from checks.base.schema import JsonValue, Malformed, Schema, valid
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.records import record
from standards_runtime.results import Err, Ok, Result

type RuleSetting = JsonValue
type Severity = Literal["off", "allow", "warn", "error", "deny"]

SEVERITIES: Final[FrozenList[Severity]] = FrozenList((
    "off",
    "allow",
    "warn",
    "error",
    "deny",
))
NUMERIC_LEVELS: Final[Mapping[int, Severity]] = FrozenOrderedDict({
    0: "off",
    1: "warn",
    2: "deny",
})


def oxlint_rank(severity: Severity) -> int:
    match severity:
        case "off" | "allow":
            return 0
        case "warn":
            return 1
        case "error" | "deny":
            return 2
        case _:
            assert_never(severity)


@final
@record
class OxlintOverride:
    files: Sequence[str] = ()
    rules: Mapping[str, RuleSetting] = field(
        default_factory=FrozenOrderedDict[str, RuleSetting]
    )


@final
@record
class OxlintConfig:
    categories: Mapping[str, JsonValue] = field(
        default_factory=FrozenOrderedDict[str, JsonValue]
    )
    rules: Mapping[str, RuleSetting] = field(
        default_factory=FrozenOrderedDict[str, RuleSetting]
    )
    overrides: Sequence[OxlintOverride] = ()
    options: Mapping[str, JsonValue] = field(
        default_factory=FrozenOrderedDict[str, JsonValue]
    )
    ignore_patterns: Sequence[str] = field(
        default=(), metadata=FrozenOrderedDict({"alias": "ignorePatterns"})
    )


@final
@record
class OxlintInspection:
    extends_standard: bool = field(
        metadata=FrozenOrderedDict({"alias": "extendsStandard"})
    )
    project: Sequence[OxlintConfig] = ()
    standard: Sequence[OxlintConfig] = ()


def severity(value: JsonValue) -> Severity | None:
    if isinstance(value, int) and not isinstance(value, bool):
        return NUMERIC_LEVELS.get(value)
    return next((level for level in SEVERITIES if level == value), None)


def rule_severity(value: RuleSetting) -> Severity | None:
    setting = (
        next(iter(value), None) if isinstance(value, list | tuple) else value
    )
    return severity(setting)


def unknown_severities(
    config: OxlintConfig, *, path: str
) -> Iterator[Malformed]:
    yield from (
        unknown_severity(path, setting=f"categories.{name}", value=value)
        for name, value in config.categories.items()
        if severity(value) is None
    )
    rule_groups = (
        ("rules", config.rules),
        *(
            (f"overrides[{index}].rules", override.rules)
            for index, override in enumerate(config.overrides)
        ),
    )
    yield from (
        unknown_severity(path, setting=f"{group}.{rule}", value=setting)
        for group, rules in rule_groups
        for rule, setting in rules.items()
        if rule_severity(setting) is None
    )


def unknown_severity(path: str, *, setting: str, value: JsonValue) -> Malformed:
    return Malformed(
        message=f"{path}: {setting} has unknown Oxlint severity in {value!r}"
    )


def checked_severities[T](
    config: T, *, checked: Sequence[tuple[OxlintConfig, str]]
) -> Result[T, Malformed]:
    unknown = next(
        (
            found
            for each, path in checked
            for found in unknown_severities(each, path=path)
        ),
        None,
    )
    return Err(error=unknown) if unknown is not None else Ok(value=config)


OXLINT_INSPECTION: Final[Schema[OxlintInspection]] = Schema(
    name="OxlintInspection"
)
OXLINT_SETTINGS: Final[Schema[OxlintConfig]] = Schema(name="OxlintConfig")


def oxlint_inspection_of(
    document: OxlintInspection | Malformed, *, path: str, standard_path: str
) -> Result[OxlintInspection, Malformed]:
    inspected = valid(document)
    if isinstance(inspected, Err):
        return inspected
    return checked_severities(
        inspected.value,
        checked=(
            *((config, standard_path) for config in inspected.value.standard),
            *((config, path) for config in inspected.value.project),
        ),
    )


def oxlint_config_of(
    document: OxlintConfig | Malformed, *, path: str
) -> Result[OxlintConfig, Malformed]:
    config = valid(document)
    if isinstance(config, Err):
        return config
    return checked_severities(config.value, checked=((config.value, path),))


@final
@record
class TsConfig:
    compiler_options: Mapping[str, JsonValue] = field(
        default_factory=FrozenOrderedDict[str, JsonValue],
        metadata=FrozenOrderedDict({"alias": "compilerOptions"}),
    )
