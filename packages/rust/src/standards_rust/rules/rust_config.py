import json
from typing import Literal, NotRequired, TypedDict
lazy from collections.abc import Mapping, Sequence

from checks.base.exceptions import FLAKY
from checks.base.schema import Malformed, Schema, TomlValue, valid
from ordered.types import FrozenList
lazy from checks.base.exceptions import Exceptions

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
NEXTEST_CONFIG: Schema[NextestConfig] = Schema("NextestConfig", "toml")
MUTANTS_CONFIG: Schema[MutantsConfig] = Schema("MutantsConfig", "toml")


def cargo_lints(document: CargoManifest | Malformed) -> CargoLints:
    manifest = valid(document)
    package = manifest.get("lints")
    workspace = manifest.get("workspace", CargoWorkspace())
    if package and not package.get("workspace"):
        return package
    return workspace.get("lints", CargoLints())


def proptest_cases(document: CargoConfig | Malformed) -> int | None:
    config = valid(document)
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


def nextest_retries(document: NextestConfig | Malformed) -> bool:
    config = valid(document)
    return "retries" in config or any(
        "retries" in profile
        or any("retries" in entry for entry in profile.get("overrides", ()))
        for profile in config.get("profile", {}).values()
    )


def nextest_config(exceptions: Exceptions) -> FrozenList[str]:
    return FrozenList(
        line
        for glob in exceptions.paths(FLAKY)
        for line in (
            "[[profile.default.overrides]]",
            f"filter = {json.dumps(f'test(#{glob})')}",
            "retries = 1",
        )
    )
