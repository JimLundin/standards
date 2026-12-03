from typing import Literal, NotRequired, TypedDict
lazy from collections.abc import Mapping, Sequence

from checks.core.schema import TomlValue
from checks.core.values import Schema

type LintLevel = Literal["allow", "warn", "expect", "deny", "forbid"]


class LintOptions(TypedDict):
    level: LintLevel
    priority: NotRequired[int]


type Lint = LintLevel | LintOptions


class CargoLints(TypedDict, total=False, extra_items=TomlValue):
    rust: Mapping[str, Lint]
    clippy: Mapping[str, Lint]
    workspace: bool


class CargoWorkspace(TypedDict, total=False, extra_items=TomlValue):
    lints: CargoLints


class CargoManifest(TypedDict, total=False, extra_items=TomlValue):
    lints: CargoLints
    workspace: CargoWorkspace


class CargoEnvValue(TypedDict):
    value: str | int
    force: NotRequired[bool]
    relative: NotRequired[bool]


class CargoEnv(TypedDict, total=False, extra_items=TomlValue):
    PROPTEST_CASES: str | int | CargoEnvValue


class CargoConfig(TypedDict, total=False, extra_items=TomlValue):
    env: CargoEnv


class MutantsConfig(TypedDict, total=False, extra_items=TomlValue):
    exclude_globs: Sequence[str]
    exclude_re: Sequence[str]
    examine_globs: Sequence[str]
    examine_re: Sequence[str]


class NextestOverride(TypedDict, total=False, extra_items=TomlValue):
    retries: TomlValue


class NextestProfile(TypedDict, total=False, extra_items=TomlValue):
    retries: TomlValue
    overrides: Sequence[NextestOverride]


class NextestConfig(TypedDict, total=False, extra_items=TomlValue):
    profile: Mapping[str, NextestProfile]
    retries: TomlValue


CARGO_MANIFEST: Schema[CargoManifest] = Schema("CargoManifest", "toml")
CARGO_CONFIG: Schema[CargoConfig] = Schema("CargoConfig", "toml")
MUTANTS_CONFIG: Schema[MutantsConfig] = Schema("MutantsConfig", "toml")
NEXTEST_CONFIG: Schema[NextestConfig] = Schema("NextestConfig", "toml")


def cargo_lints(manifest: CargoManifest) -> CargoLints:
    package = manifest.get("lints", CargoLints())
    workspace = manifest.get("workspace", CargoWorkspace())
    if package and not package.get("workspace", False):
        return package
    return workspace.get("lints", CargoLints())


def proptest_cases(config: CargoConfig) -> int | None:
    env = config.get("env", CargoEnv())
    setting = env.get("PROPTEST_CASES")
    value = setting.get("value") if isinstance(setting, dict) else setting
    if value is None:
        return None
    if isinstance(value, int):
        if value >= 0:
            return value
    elif value.isdecimal():
        return int(value)
    msg = "env.PROPTEST_CASES must be a non-negative integer"
    raise ValueError(msg)


def nextest_retries(config: NextestConfig) -> bool:
    return "retries" in config or any(
        "retries" in profile
        or any("retries" in entry for entry in profile.get("overrides", ()))
        for profile in config.get("profile", {}).values()
    )
