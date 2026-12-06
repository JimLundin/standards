import pytest
from ordered.types import FrozenList, FrozenOrderedDict
from standards_rust.gates.rust import install_fix, program_of
from standards_testkit.fixes import assert_names_the_fix

from checks.base.schema import InvalidInputError
from checks.plan.tools import Tool, at_pin, cache_parts, due, mismatch
from checks.runtime.pins import Pins, decode_pins

PINS = Pins(
    python="3.15.2",
    versions=FrozenOrderedDict({"PYTHON": "3.15.2", "NODE": "26.13.1"}),
)
NODE = Tool(
    "NODE",
    FrozenList(("node", "--version")),
    "nvm install {}, or another way to put Node {} on PATH",
)


def test_tools_env_decodes_into_the_python_pin_and_every_version() -> None:
    pins = decode_pins("# a comment\nUV=0.13.8\nPYTHON=3.15.2\nlower=1\n")
    assert pins == Pins(
        python="3.15.2",
        versions=FrozenOrderedDict({"UV": "0.13.8", "PYTHON": "3.15.2"}),
    )


def test_tools_env_without_a_python_pin_is_invalid() -> None:
    with pytest.raises(InvalidInputError) as raised:
        _ = decode_pins("UV=0.13.8\n")
    assert_names_the_fix(str(raised.value))


@pytest.mark.parametrize(
    "found", ["v26.13.1", "node 26.13.1 (x64)", "26.13.1", "tool-26.13.1"]
)
def test_a_version_at_the_pin_is_found_anywhere_in_the_line(found: str) -> None:
    assert at_pin(found, "26.13.1")


@pytest.mark.parametrize(
    "found", ["v26.13.10", "126.13.1", "26.13.1.2", "0.26.13.1", "26x13y1", ""]
)
def test_a_longer_or_different_version_is_not_at_the_pin(found: str) -> None:
    assert not at_pin(found, "26.13.1")


def test_a_tool_at_its_pin_gives_no_mismatch() -> None:
    assert mismatch(NODE, PINS.versions, "v26.13.1", "tools.env") is None


def test_a_mismatch_names_the_tool_the_pin_and_the_install_command() -> None:
    assert mismatch(
        NODE, PINS.versions, "v22.23.5", "/standards/tools.env"
    ) == (
        "v22.23.5 is not NODE=26.13.1 from /standards/tools.env; install it"
        " with: nvm install 26.13.1, or another way to put Node 26.13.1 on"
        " PATH"
    )


def test_a_tool_is_due_from_its_tier_upward() -> None:
    step = Tool("NODE", FrozenList(("a",)), "b", tier="step")
    release = Tool("NODE", FrozenList(("c",)), "d", tier="release")
    declared = FrozenList((NODE, step, release))
    assert due(declared, "commit") == FrozenList((NODE,))
    assert due(declared, "step") == FrozenList((NODE, step))
    assert due(declared, "release") == declared


def test_the_standards_cache_wins_over_every_other_folder() -> None:
    variables = {
        "STANDARDS_CACHE": "/set",
        "LOCALAPPDATA": "/local",
        "XDG_CACHE_HOME": "/xdg",
    }
    assert cache_parts(variables, "/home", windows=True) == ("/set",)


def test_windows_caches_under_the_local_app_data() -> None:
    variables = {"LOCALAPPDATA": "/local", "XDG_CACHE_HOME": "/xdg"}
    found = cache_parts(variables, "/home", windows=True)
    assert found == ("/local", "standards")
    assert cache_parts(variables, "/home", windows=False) == (
        "/xdg",
        "standards",
    )


def test_without_a_cache_variable_the_cache_is_in_the_home() -> None:
    empty = {"STANDARDS_CACHE": "", "LOCALAPPDATA": "", "XDG_CACHE_HOME": ""}
    expected = ("/home", ".cache", "standards")
    assert cache_parts(empty, "/home", windows=True) == expected
    assert cache_parts({"LOCALAPPDATA": "/local"}, "/home", windows=False) == (
        expected
    )


def test_a_cargo_subcommand_is_the_program_cargo_runs() -> None:
    nextest = Tool("NEXTEST", FrozenList(("cargo", "nextest", "--version")), "")
    assert program_of(nextest) == "cargo-nextest"
    assert program_of(Tool("CARGO", FrozenList(("cargo",)), "")) == "cargo"
    assert program_of(NODE) == "node"


def test_a_missing_tool_s_fix_runs_its_pinned_install() -> None:
    nextest = Tool(
        "NEXTEST",
        FrozenList(("cargo", "nextest", "--version")),
        "cargo install --locked cargo-nextest@{}",
    )
    pins = FrozenOrderedDict({"NEXTEST": "0.9.152", **PINS.versions})
    tools = FrozenList((NODE, nextest))
    assert install_fix("cargo-nextest", tools, pins) == (
        "run cargo install --locked cargo-nextest@0.9.152"
    )
    assert install_fix("node", tools, pins) == (
        "run nvm install 26.13.1, or another way to put Node 26.13.1 on PATH"
    )


def test_a_tool_without_a_pin_or_a_declaration_is_installed_by_name() -> None:
    assert install_fix("cargo", FrozenList((NODE,)), PINS.versions) == (
        "install cargo"
    )
    assert install_fix("node", FrozenList((NODE,)), FrozenOrderedDict()) == (
        "install node"
    )
