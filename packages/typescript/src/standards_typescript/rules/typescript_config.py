from dataclasses import field
from typing import Final, Literal, final
lazy from collections.abc import Iterator, Mapping, Sequence

from checks.base.schema import JsonValue, Malformed, Schema, valid
from standards_runtime.collections import FrozenOrderedDict
from standards_runtime.records import record
from standards_runtime.results import Err, Ok, Result, collected, mapped

type RuleSetting = JsonValue
type Severity = Literal["off", "allow", "warn", "error", "deny"]

OXLINT_RANKS: Final[Mapping[Severity, int]] = FrozenOrderedDict({
    "off": 0,
    "allow": 0,
    "warn": 1,
    "error": 2,
    "deny": 2,
})
NUMERIC_LEVELS: Final[Mapping[int, Severity]] = FrozenOrderedDict({
    0: "off",
    1: "warn",
    2: "deny",
})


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
    return next((level for level in OXLINT_RANKS if level == value), None)


def rule_severity(value: RuleSetting) -> Severity | None:
    setting = (
        next(iter(value), None) if isinstance(value, list | tuple) else value
    )
    return severity(setting)


@final
@record
class UnknownSeverity:
    path: str
    setting: str
    shown: str

    @property
    def problem(self) -> str:
        return f"{self.setting} has unknown Oxlint severity in {self.shown}"

    @property
    def message(self) -> str:
        return f"{self.path}: {self.problem}"


def unknown_severities(config: OxlintConfig) -> Iterator[tuple[str, JsonValue]]:
    yield from (
        (f"categories.{name}", value)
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
        (f"{group}.{rule}", setting)
        for group, rules in rule_groups
        for rule, setting in rules.items()
        if rule_severity(setting) is None
    )


def checked_severities(
    config: OxlintConfig, *, path: str
) -> Result[OxlintConfig, UnknownSeverity]:
    match next(unknown_severities(config), None):
        case (setting, value):
            return Err(
                error=UnknownSeverity(
                    path=path, setting=setting, shown=repr(value)
                )
            )
        case _:
            return Ok(value=config)


OXLINT_INSPECTION: Final[Schema[OxlintInspection]] = Schema(
    name="OxlintInspection"
)
OXLINT_SETTINGS: Final[Schema[OxlintConfig]] = Schema(name="OxlintConfig")


def oxlint_inspection_of(
    document: OxlintInspection | Malformed, *, path: str, standard_path: str
) -> Result[OxlintInspection, UnknownSeverity]:
    inspected = valid(document)
    return mapped(
        collected((
            *(
                checked_severities(config, path=standard_path)
                for config in inspected.standard
            ),
            *(
                checked_severities(project, path=path)
                for project in inspected.project
            ),
        )),
        change=lambda _: inspected,
    )


def oxlint_config_of(
    document: OxlintConfig | Malformed, *, path: str
) -> Result[OxlintConfig, UnknownSeverity]:
    return checked_severities(valid(document), path=path)


@final
@record
class TsConfig:
    compiler_options: Mapping[str, JsonValue] = field(
        default_factory=FrozenOrderedDict[str, JsonValue],
        metadata=FrozenOrderedDict({"alias": "compilerOptions"}),
    )
