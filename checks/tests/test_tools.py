from typing import Final

import pytest
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_testkit.fixes import assert_names_the_fix
from standards_testkit.helpers import present

from checks.base.schema import Malformed
from checks.plan.tools import Tool, at_pin, cache_parts, mismatch
from checks.runtime.pins import Pins, decode_pins

PINS: Final = Pins(
    python="3.15.2",
    versions=FrozenOrderedDict({"PYTHON": "3.15.2", "NODE": "26.13.1"}),
)
NODE: Final = Tool(
    pin="NODE",
    version=FrozenList(("node", "--version")),
    install="nvm install {}, or another way to put Node {} on PATH",
)


def test_tools_env_decodes_into_the_python_pin_and_every_version() -> None:
    pins = present(
        decode_pins("# a comment\nUV=0.13.8\nPYTHON=3.15.2\nlower=1\n")
    )
    assert pins == Pins(
        python="3.15.2",
        versions=FrozenOrderedDict({"UV": "0.13.8", "PYTHON": "3.15.2"}),
    )


def test_tools_env_without_a_python_pin_is_invalid() -> None:
    found = decode_pins("UV=0.13.8\n")
    assert isinstance(found, Malformed)
    assert_names_the_fix(found.message)


@pytest.mark.parametrize(
    "found",
    FrozenList(("v26.13.1", "node 26.13.1 (x64)", "26.13.1", "tool-26.13.1")),
)
def test_a_version_at_the_pin_is_found_anywhere_in_the_line(found: str) -> None:
    assert at_pin(found, pin="26.13.1")


@pytest.mark.parametrize(
    "found",
    FrozenList((
        "v26.13.10",
        "126.13.1",
        "26.13.1.2",
        "0.26.13.1",
        "26x13y1",
        "",
    )),
)
def test_a_longer_or_different_version_is_not_at_the_pin(found: str) -> None:
    assert not at_pin(found, pin="26.13.1")


def test_a_tool_at_its_pin_gives_no_mismatch() -> None:
    assert (
        mismatch(NODE, pins=PINS.versions, found="v26.13.1", source="tools.env")
        is None
    )


def test_a_mismatch_names_the_tool_the_pin_and_the_install_command() -> None:
    assert mismatch(
        NODE,
        pins=PINS.versions,
        found="v22.23.5",
        source="/standards/tools.env",
    ) == (
        "v22.23.5 is not NODE=26.13.1 from /standards/tools.env; install it"
        " with: nvm install 26.13.1, or another way to put Node 26.13.1 on"
        " PATH"
    )


def test_windows_caches_under_the_local_app_data() -> None:
    variables = FrozenOrderedDict({
        "LOCALAPPDATA": "/local",
        "XDG_CACHE_HOME": "/xdg",
    })
    found = cache_parts(variables, home="/home", windows=True)
    assert found == ("/local", "standards")
    assert cache_parts(variables, home="/home", windows=False) == (
        "/xdg",
        "standards",
    )


def test_without_a_cache_variable_the_cache_is_in_the_home() -> None:
    empty = FrozenOrderedDict({"LOCALAPPDATA": "", "XDG_CACHE_HOME": ""})
    expected = ("/home", ".cache", "standards")
    assert cache_parts(empty, home="/home", windows=True) == expected
    assert cache_parts(
        FrozenOrderedDict({"LOCALAPPDATA": "/local"}),
        home="/home",
        windows=False,
    ) == (expected)
