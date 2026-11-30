from dataclasses import dataclass, field
lazy from collections.abc import Mapping, Sequence

from ordered import FrozenOrderedDict

from checks.core.decoding import JsonValue

type RuleSetting = str | list[JsonValue]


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
    categories: Mapping[str, str] = field(
        default_factory=FrozenOrderedDict[str, str]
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
class TsConfig:
    compiler_options: Mapping[str, JsonValue] = field(
        default_factory=FrozenOrderedDict[str, JsonValue],
        metadata={"alias": "compilerOptions"},
    )
