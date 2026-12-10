from collections.abc import Mapping, Sequence
from json import dumps
from typing import Final, Literal, NotRequired, TypedDict

from checks.base.exceptions import FLAKY
from checks.base.schema import (
    EMPTY_MAPPING,
    JsonValue,
    Malformed,
    Schema,
    TomlValue,
)
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.results import Err, Ok, Result
lazy from checks.base.exceptions import Exceptions

type LintLevel = Literal["allow", "warn", "expect", "deny", "forbid"]


class LintOptions(TypedDict, extra_items=TomlValue):
    level: LintLevel
    priority: NotRequired[int]


type Lint = LintLevel | LintOptions


class CargoLints(TypedDict, total=False, extra_items=TomlValue):
    rust: Mapping[str, Lint]
    clippy: Mapping[str, Lint]
    workspace: bool


class DependencySpec(TypedDict, total=False, extra_items=TomlValue):
    path: str
    workspace: bool


type CargoDependencies = Mapping[str, str | DependencySpec]


class CargoInherited(TypedDict, extra_items=TomlValue):
    workspace: bool


class CargoStandards(TypedDict, total=False, extra_items=TomlValue):
    layer: JsonValue


class CargoMetadataTable(TypedDict, total=False, extra_items=TomlValue):
    standards: CargoStandards


class CargoPackageTable(TypedDict, total=False, extra_items=TomlValue):
    name: str
    publish: bool | Sequence[str] | CargoInherited
    build: bool | str
    autolib: bool
    autobins: bool
    autoexamples: bool
    autotests: bool
    autobenches: bool
    metadata: CargoMetadataTable


CargoTarget: Final = TypedDict(
    "CargoTarget",
    {"name": str, "path": str, "crate-type": Sequence[str], "proc-macro": bool},
    total=False,
    extra_items=TomlValue,
)


CargoPlatform: Final = TypedDict(
    "CargoPlatform",
    {
        "dependencies": CargoDependencies,
        "dev-dependencies": CargoDependencies,
        "build-dependencies": CargoDependencies,
    },
    total=False,
    extra_items=TomlValue,
)


class CargoSharedPackage(TypedDict, total=False, extra_items=TomlValue):
    publish: bool | Sequence[str]


class CargoWorkspace(TypedDict, total=False, extra_items=TomlValue):
    lints: CargoLints
    members: Sequence[str]
    dependencies: CargoDependencies
    package: CargoSharedPackage


CargoManifest: Final = TypedDict(
    "CargoManifest",
    {
        "lints": CargoLints,
        "workspace": CargoWorkspace,
        "package": CargoPackageTable,
        "lib": CargoTarget,
        "bin": Sequence[CargoTarget],
        "example": Sequence[CargoTarget],
        "test": Sequence[CargoTarget],
        "bench": Sequence[CargoTarget],
        "dependencies": CargoDependencies,
        "dev-dependencies": CargoDependencies,
        "build-dependencies": CargoDependencies,
        "target": Mapping[str, CargoPlatform],
    },
    total=False,
    extra_items=TomlValue,
)


class CargoEnvValue(TypedDict, extra_items=TomlValue):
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


CARGO_MANIFEST: Final[Schema[CargoManifest]] = Schema(
    name="CargoManifest", form="toml"
)
CARGO_CONFIG: Final[Schema[CargoConfig]] = Schema(
    name="CargoConfig", form="toml"
)
NEXTEST_CONFIG: Final[Schema[NextestConfig]] = Schema(
    name="NextestConfig", form="toml"
)
MUTANTS_CONFIG: Final[Schema[MutantsConfig]] = Schema(
    name="MutantsConfig", form="toml"
)


def cargo_lints(manifest: CargoManifest) -> CargoLints:
    package = manifest.get("lints")
    workspace = manifest.get("workspace", CargoWorkspace())
    if package and not package.get("workspace"):
        return package
    return workspace.get("lints", CargoLints())


UNCOUNTED: Final = Malformed(
    message="env.PROPTEST_CASES must be a non-negative integer"
)


def proptest_cases(config: CargoConfig) -> Result[int | None, Malformed]:
    env = config.get("env", CargoEnv())
    setting = env.get("PROPTEST_CASES")
    match setting.get("value") if isinstance(setting, Mapping) else setting:
        case None:
            return Ok(value=None)
        case int() as cases if cases >= 0:
            return Ok(value=cases)
        case str() as cases if cases.isdecimal():
            return Ok(value=int(cases))
        case _:
            return Err(error=UNCOUNTED)


def nextest_retries(config: NextestConfig) -> bool:
    return "retries" in config or any(
        "retries" in profile
        or any("retries" in entry for entry in profile.get("overrides", ()))
        for profile in config.get("profile", EMPTY_MAPPING).values()
    )


def nextest_config(exceptions: Exceptions, *, junit: str) -> str:
    overrides = (
        line
        for glob in exceptions.paths(FLAKY)
        for line in (
            "[[profile.default.overrides]]",
            f"filter = {dumps(f'test(#{glob})')}",
            "retries = 1",
        )
    )
    return "".join(
        f"{line}\n"
        for line in (
            *overrides,
            "[profile.default.junit]",
            f"path = {dumps(junit)}",
        )
    )


BANS: Final = FrozenList((
    "-D",
    "clippy::disallowed_types",
    "-D",
    "clippy::disallowed_methods",
    "-D",
    "clippy::disallowed_macros",
))
FLAGS: Final = FrozenOrderedDict({
    "allow": "-A",
    "warn": "-W",
    "deny": "-D",
    "forbid": "-F",
})


def declares_lints(manifest: CargoManifest) -> bool:
    return "lints" in manifest or "lints" in manifest.get(
        "workspace", EMPTY_MAPPING
    )


def fragment_lints(fragment: CargoManifest) -> FrozenList[str]:
    lints = fragment.get("lints", CargoLints())
    sections = (
        ("", lints.get("rust", EMPTY_MAPPING)),
        ("clippy::", lints.get("clippy", EMPTY_MAPPING)),
    )
    settings = (
        (prefix, name, setting)
        for prefix, section in sections
        for name, setting in section.items()
    )
    return FrozenList(
        word
        for prefix, name, setting in settings
        if (
            flag := FLAGS.get(
                setting if isinstance(setting, str) else setting.get("level")
            )
        )
        is not None
        for word in (flag, f"{prefix}{name}")
    )
