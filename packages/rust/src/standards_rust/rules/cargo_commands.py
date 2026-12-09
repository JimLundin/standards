import re
from typing import Final
lazy from collections.abc import Mapping, Sequence

from checks.base.values import required
from checks.plan.tools import PLACEHOLDER
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet
lazy from checks.plan.tools import Tool

PROPTEST: Final = "PROPTEST_CASES"
PROPTEST_CASES: Final = FrozenOrderedDict({PROPTEST: "1024"})
LIBRARY: Final = "lib.rs"
SOURCES: Final = "src"
NEXTEST: Final = "nextest"
MUTATED: Final = FrozenOrderedSet((0, 2, 3))
MUTANTS_PROFILE: Final = re.compile(r"^\[profile\.mutants\]", re.MULTILINE)


def wraps_sccache(environment: FrozenOrderedDict[str, str]) -> bool:
    incremental = environment.get("CARGO_INCREMENTAL", "0") != "0"
    return not (environment.get("RUSTC_WRAPPER") or incremental)


def package_filter(selected: Sequence[str]) -> FrozenList[str]:
    if not selected:
        return FrozenList()
    expression = " | ".join(f"package(={name})" for name in selected)
    return FrozenList(("-E", expression))


def nextest_argv(
    cargo: Sequence[str], selected: Sequence[str], config: str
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
        "--run-ignored",
        "all",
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
