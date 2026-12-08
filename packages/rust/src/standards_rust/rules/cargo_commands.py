import re
lazy from collections.abc import Mapping, Sequence

from checks.base.values import required
from checks.plan.tools import PLACEHOLDER
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet
lazy from checks.plan.tools import Tool

PROPTEST = "PROPTEST_CASES"
LIBRARY = "lib.rs"
SOURCES = "src"
NEXTEST = "nextest"
MUTATED = FrozenOrderedSet((0, 2, 3))
MUTANTS_PROFILE = re.compile(r"^\[profile\.mutants\]", re.MULTILINE)


def wraps_sccache(environment: FrozenOrderedDict[str, str]) -> bool:
    incremental = environment.get("CARGO_INCREMENTAL", "0") != "0"
    return not (environment.get("RUSTC_WRAPPER") or incremental)


def proptest_cases(
    config: bytes, *, release: bool
) -> FrozenOrderedDict[str, str]:
    if release:
        return FrozenOrderedDict({PROPTEST: "1024"})
    if PROPTEST.encode() in config:
        return FrozenOrderedDict()
    return FrozenOrderedDict({PROPTEST: "16"})


def package_filter(selected: Sequence[str]) -> FrozenList[str]:
    if not selected:
        return FrozenList()
    expression = " | ".join(f"package(={name})" for name in selected)
    return FrozenList(("-E", expression))


def nextest_argv(
    cargo: Sequence[str], selected: Sequence[str], config: str, *, release: bool
) -> FrozenList[str]:
    return FrozenList((
        *cargo,
        NEXTEST,
        "run",
        "--workspace",
        *package_filter(selected),
        "--no-fail-fast",
        "--no-tests=warn",
        "--hide-progress-bar",
        "--status-level",
        "pass",
        "--tool-config-file",
        f"standards:{config}",
        "--final-status-level",
        "flaky",
        *(("--run-ignored", "all") if release else ()),
    ))


def mutation_options(config: str, manifest: str | None) -> FrozenList[str]:
    profiled = manifest is not None and MUTANTS_PROFILE.search(manifest)
    return FrozenList((
        "--config",
        config,
        *(() if profiled else ("--profile", "test")),
    ))


def mutants_flags(
    options: Sequence[str], excluded: Sequence[str], selected: Sequence[str]
) -> FrozenList[str]:
    return FrozenList((
        *options,
        *(word for name in selected for word in ("--package", name)),
        "--test-tool",
        NEXTEST,
        *(word for path in excluded for word in ("--exclude", path)),
    ))


def library_file(name: str, *, sourced: bool) -> bool:
    return sourced and name == LIBRARY


def sources_below(name: str, *, sourced: bool) -> bool:
    return sourced or name == SOURCES


def program_of(tool: Tool) -> str:
    first, *rest = tool.version
    return "-".join((first, *rest[:1])) if first == "cargo" else first


def install_fix(
    program: str, tools: Sequence[Tool], pins: Mapping[str, str]
) -> str:
    found = next(
        (
            tool
            for tool in tools
            if program_of(tool) == program and tool.pin in pins
        ),
        None,
    )
    if found is None:
        return f"install {program}"
    return (
        f"run {found.install.replace(PLACEHOLDER, required(pins, found.pin))}"
    )
