import re
lazy from collections.abc import Sequence

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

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
