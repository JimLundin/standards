from dataclasses import field
from typing import Final, Literal, assert_never, final
lazy from collections.abc import Mapping, Sequence

from checks.base.schema import (
    InvalidInputError,
    JsonValue,
    Malformed,
    Schema,
    valid,
)
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.records import record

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
        default=(), metadata={"alias": "ignorePatterns"}
    )


@final
@record
class OxlintInspection:
    extends_standard: bool = field(metadata={"alias": "extendsStandard"})
    project: Sequence[OxlintConfig] = ()
    standard: Sequence[OxlintConfig] = ()


def severity(value: JsonValue) -> Severity | None:
    if isinstance(value, int) and not isinstance(value, bool):
        return NUMERIC_LEVELS.get(value)
    return next((level for level in SEVERITIES if level == value), None)


def rule_severity(value: RuleSetting) -> Severity | None:
    setting = next(iter(value), None) if isinstance(value, list) else value
    return severity(setting)


def checked_severities(config: OxlintConfig, *, path: str) -> None:
    for name, value in config.categories.items():
        if severity(value) is None:
            reject_severity(path, setting=f"categories.{name}", value=value)
    rule_groups = (
        ("rules", config.rules),
        *(
            (f"overrides[{index}].rules", override.rules)
            for index, override in enumerate(config.overrides)
        ),
    )
    for group, rules in rule_groups:
        for rule, setting in rules.items():
            if rule_severity(setting) is None:
                reject_severity(path, setting=f"{group}.{rule}", value=setting)


def reject_severity(path: str, *, setting: str, value: JsonValue) -> None:
    message = f"{path}: {setting} has unknown Oxlint severity in {value!r}"
    raise InvalidInputError(message)


OXLINT_INSPECTION: Final[Schema[OxlintInspection]] = Schema(
    name="OxlintInspection"
)
OXLINT_SETTINGS: Final[Schema[OxlintConfig]] = Schema(name="OxlintConfig")


def oxlint_inspection_of(
    document: OxlintInspection | Malformed, *, path: str, standard_path: str
) -> OxlintInspection:
    inspected = valid(document)
    for config in inspected.standard:
        checked_severities(config, path=standard_path)
    for project in inspected.project:
        checked_severities(project, path=path)
    return inspected


def oxlint_config_of(
    document: OxlintConfig | Malformed, *, path: str
) -> OxlintConfig:
    config = valid(document)
    checked_severities(config, path=path)
    return config


@final
@record
class TsConfig:
    compiler_options: Mapping[str, JsonValue] = field(
        default_factory=FrozenOrderedDict[str, JsonValue],
        metadata={"alias": "compilerOptions"},
    )
