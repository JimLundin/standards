import pytest

from standards_rust.rules.target_cache import (
    FullBuildError,
    NoCompilerError,
    compiler_version,
    stamped_commit,
    unchanged_config,
)

COMMIT = "a" * 40


def test_the_compiler_version_drops_only_the_trailing_newlines() -> None:
    printed = " rustc 1.99.0-X \n\n"
    assert compiler_version(0, printed, "") == " rustc 1.99.0-X "
    assert compiler_version(0, "rustc 1.99.0-X\n", "") == "rustc 1.99.0-X"


def test_a_failing_compiler_reports_its_stripped_errors() -> None:
    with pytest.raises(NoCompilerError) as raised:
        _ = compiler_version(1, "rustc 1.99.0\n", "  no toolchain \n")
    assert raised.value.reason == "no toolchain"
    assert str(raised.value) == "no toolchain"


def test_a_stamp_holds_one_commit_amid_whitespace() -> None:
    assert stamped_commit("target", f" {COMMIT}\n") == COMMIT


@pytest.mark.parametrize("stamp", [None, "", f"{COMMIT}0", COMMIT.upper()])
def test_a_stamp_without_a_commit_needs_a_full_build(stamp: str | None) -> None:
    with pytest.raises(FullBuildError) as raised:
        _ = stamped_commit("out", stamp)
    assert raised.value.reason == "out/.built-from holds no commit"
    assert str(raised.value) == "out/.built-from holds no commit"


def test_changed_build_config_names_every_file() -> None:
    unchanged_config(COMMIT, ("src/lib.rs", "README.md"))
    with pytest.raises(FullBuildError) as raised:
        unchanged_config(
            COMMIT, ("Cargo.toml", "src/lib.rs", "core/.cargo/config.toml")
        )
    assert raised.value.reason == (
        f"Cargo.toml, core/.cargo/config.toml changed since {COMMIT}"
    )
