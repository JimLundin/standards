from dataclasses import dataclass, field
from typing import Literal, cast
lazy from collections.abc import Mapping, Sequence

from ordered.types import FrozenOrderedDict

from checks.base.schema import (
    InvalidInputError,
    JsonValue,
    Malformed,
    Schema,
    valid,
)

type RuleSetting = JsonValue
type Severity = Literal["off", "allow", "warn", "error", "deny"]

OXLINT_RANKS: Mapping[Severity, int] = FrozenOrderedDict({
    "off": 0,
    "allow": 0,
    "warn": 1,
    "error": 2,
    "deny": 2,
})
NUMERIC_LEVELS: Mapping[int, Severity] = FrozenOrderedDict({
    0: "off",
    1: "warn",
    2: "deny",
})


@dataclass(frozen=True, slots=True)
class JsPlugin:
    name: str | None = None


@dataclass(frozen=True, slots=True)
class OxlintOverride:
    files: Sequence[str] = ()
    rules: Mapping[str, RuleSetting] = field(
        default_factory=FrozenOrderedDict[str, RuleSetting]
    )


@dataclass(frozen=True, slots=True)
class OxlintConfig:
    categories: Mapping[str, JsonValue] = field(
        default_factory=FrozenOrderedDict[str, JsonValue]
    )
    rules: Mapping[str, RuleSetting] = field(
        default_factory=FrozenOrderedDict[str, RuleSetting]
    )
    js_plugins: Sequence[str | JsPlugin] = field(
        default=(), metadata={"alias": "jsPlugins"}
    )
    overrides: Sequence[OxlintOverride] = ()
    options: Mapping[str, JsonValue] = field(
        default_factory=FrozenOrderedDict[str, JsonValue]
    )
    ignore_patterns: Sequence[str] = field(
        default=(), metadata={"alias": "ignorePatterns"}
    )


@dataclass(frozen=True, slots=True)
class OxlintInspection:
    extends_standard: bool = field(metadata={"alias": "extendsStandard"})
    project: Sequence[OxlintConfig] = ()
    standard: Sequence[OxlintConfig] = ()


def severity(value: JsonValue) -> Severity | None:
    match value:
        case str() if value in OXLINT_RANKS:
            return cast("Severity", value)
        case int() if not isinstance(value, bool):
            return NUMERIC_LEVELS.get(value)
        case _:
            return None


def rule_severity(value: RuleSetting) -> Severity | None:
    setting = next(iter(value), None) if isinstance(value, list) else value
    return severity(setting)


def checked_severities(config: OxlintConfig, path: str) -> None:
    for name, value in config.categories.items():
        if severity(value) is None:
            reject_severity(path, f"categories.{name}", value)
    rule_groups = (
        ("rules", config.rules),
        *(
            (f"overrides[{index}].rules", override.rules)
            for index, override in enumerate(config.overrides)
        ),
    )
    for group, rules in rule_groups:
        for name, value in rules.items():
            if rule_severity(value) is None:
                reject_severity(path, f"{group}.{name}", value)


def reject_severity(path: str, setting: str, value: JsonValue) -> None:
    message = f"{path}: {setting} has unknown Oxlint severity in {value!r}"
    raise InvalidInputError(message)


OXLINT_INSPECTION: Schema[OxlintInspection] = Schema("OxlintInspection")
OXLINT_SETTINGS: Schema[OxlintConfig] = Schema("OxlintConfig")


def oxlint_inspection_of(
    document: OxlintInspection | Malformed, path: str, standard_path: str
) -> OxlintInspection:
    inspected = valid(document)
    for config in inspected.standard:
        checked_severities(config, standard_path)
    for config in inspected.project:
        checked_severities(config, path)
    return inspected


def oxlint_config_of(
    document: OxlintConfig | Malformed, path: str
) -> OxlintConfig:
    config = valid(document)
    checked_severities(config, path)
    return config


@dataclass(frozen=True, slots=True)
class TsConfig:
    compiler_options: Mapping[str, JsonValue] = field(
        default_factory=FrozenOrderedDict[str, JsonValue],
        metadata={"alias": "compilerOptions"},
    )
