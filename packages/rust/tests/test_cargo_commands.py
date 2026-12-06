from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from standards_rust.rules.cargo_commands import (
    LIBRARY,
    MUTATED,
    NEXTEST,
    PROPTEST,
    SOURCES,
    library_file,
    mutants_flags,
    mutation_options,
    nextest_argv,
    package_filter,
    proptest_cases,
    sources_below,
    wraps_sccache,
)

CARGO = FrozenList(("cargo", "+nightly"))
CONFIG = "/standards/packages/rust/config/mutants.toml"


def test_proptest_cases_follow_the_tier_and_the_project_config() -> None:
    assert PROPTEST == "PROPTEST_CASES"
    assert proptest_cases(b"", release=True) == FrozenOrderedDict({
        PROPTEST: "1024"
    })
    assert proptest_cases(b"PROPTEST_CASES = 8", release=True) == (
        FrozenOrderedDict({PROPTEST: "1024"})
    )
    assert proptest_cases(b"", release=False) == FrozenOrderedDict({
        PROPTEST: "16"
    })
    assert proptest_cases(b"[env]\n", release=False) == FrozenOrderedDict({
        PROPTEST: "16"
    })
    assert (
        proptest_cases(b"[env]\nPROPTEST_CASES = 8\n", release=False)
        == FrozenOrderedDict()
    )


def test_the_package_filter_selects_each_package() -> None:
    assert package_filter(()) == FrozenList()
    assert package_filter(("app",)) == FrozenList(("-E", "package(=app)"))
    assert package_filter(("app", "core")) == FrozenList((
        "-E",
        "package(=app) | package(=core)",
    ))


def test_nextest_runs_the_selection_with_the_standard_config() -> None:
    common = ("cargo", "+nightly", "nextest", "run", "--workspace")
    rest = (
        "--no-fail-fast",
        "--no-tests=warn",
        "--hide-progress-bar",
        "--status-level",
        "pass",
        "--tool-config-file",
        "standards:/logs/nextest.toml",
        "--final-status-level",
        "flaky",
    )
    assert NEXTEST == "nextest"
    assert nextest_argv(
        CARGO, (), "/logs/nextest.toml", release=False
    ) == FrozenList((*common, *rest))
    assert nextest_argv(
        CARGO, ("app",), "/logs/nextest.toml", release=True
    ) == FrozenList((
        *common,
        "-E",
        "package(=app)",
        *rest,
        "--run-ignored",
        "all",
    ))


def test_mutation_options_use_the_test_profile_unless_one_is_declared() -> None:
    with_test = FrozenList(("--config", CONFIG, "--profile", "test"))
    assert mutation_options(CONFIG, None) == with_test
    assert mutation_options(CONFIG, "") == with_test
    assert mutation_options(CONFIG, "[profile.release]\n") == with_test
    assert mutation_options(CONFIG, "x = '[profile.mutants]'\n") == with_test
    assert mutation_options(
        CONFIG, "[package]\n\n[profile.mutants]\ninherits = 'test'\n"
    ) == FrozenList(("--config", CONFIG))


def test_mutants_flags_name_the_tester_each_package_and_each_exclusion() -> (
    None
):
    assert FrozenOrderedSet((0, 2, 3)) == MUTATED
    assert mutants_flags((), (), ()) == FrozenList(("--test-tool", "nextest"))
    assert mutants_flags(
        ("--config", CONFIG), ("src/main.rs", "src/io.rs"), ("core", "app")
    ) == FrozenList((
        "--config",
        CONFIG,
        "--package",
        "core",
        "--package",
        "app",
        "--test-tool",
        "nextest",
        "--exclude",
        "src/main.rs",
        "--exclude",
        "src/io.rs",
    ))
    assert mutants_flags((), ("a.rs",), ()) == FrozenList((
        "--test-tool",
        "nextest",
        "--exclude",
        "a.rs",
    ))


def test_a_library_is_a_lib_rs_below_a_src_folder() -> None:
    assert (LIBRARY, SOURCES) == ("lib.rs", "src")
    assert library_file("lib.rs", sourced=True)
    assert not library_file("lib.rs", sourced=False)
    assert not library_file("main.rs", sourced=True)
    assert sources_below("src", sourced=False)
    assert sources_below("nested", sourced=True)
    assert not sources_below("tests", sourced=False)


def test_sccache_wraps_only_a_plain_build() -> None:
    assert wraps_sccache(FrozenOrderedDict())
    assert wraps_sccache(FrozenOrderedDict({"CARGO_INCREMENTAL": "0"}))
    assert not wraps_sccache(FrozenOrderedDict({"CARGO_INCREMENTAL": "1"}))
    assert not wraps_sccache(FrozenOrderedDict({"RUSTC_WRAPPER": "other"}))
