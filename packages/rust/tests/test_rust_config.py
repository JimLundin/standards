import pytest
from checks.base.schema import EMPTY_MAPPING, Malformed
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.results import Err, Ok
from standards_testkit.helpers import decode_toml, entry, excepted, load

from standards_rust.rules.config import (
    CargoLints,
    CargoManifest,
    NextestConfig,
    cargo_lints,
    nextest_config,
    nextest_retries,
)
from tests.texts import proptest_cases


def lints(text: str) -> CargoLints:
    return cargo_lints(decode_toml(text, schema=CargoManifest))


def test_package_lints_win_unless_they_defer_to_the_workspace() -> None:
    workspace = '[workspace.lints.rust]\nunsafe_code = "forbid"\n'
    assert lints(
        f'[lints.rust]\ndead_code = "deny"\n{workspace}'
    ) == FrozenOrderedDict({"rust": FrozenOrderedDict({"dead_code": "deny"})})
    assert lints(
        f"[lints]\nworkspace = true\n{workspace}"
    ) == FrozenOrderedDict({
        "rust": FrozenOrderedDict({"unsafe_code": "forbid"})
    })
    assert lints(workspace) == FrozenOrderedDict({
        "rust": FrozenOrderedDict({"unsafe_code": "forbid"})
    })


def test_a_manifest_without_lints_has_none() -> None:
    assert lints('[package]\nname = "core"\n') == EMPTY_MAPPING
    assert lints("[lints]\nworkspace = true\n") == EMPTY_MAPPING


@pytest.mark.parametrize(
    ("text", "expected"),
    FrozenList((
        ("retries = 2\n", True),
        ("[profile.ci]\nretries = 1\n", True),
        ("[[profile.ci.overrides]]\nretries = 1\n", True),
        ('[profile.ci]\nslow-timeout = "60s"\n', False),
        ('[[profile.ci.overrides]]\nfilter = "all()"\n', False),
        ("", False),
    )),
)
def test_nextest_retries_anywhere_in_the_config(
    text: str, *, expected: bool
) -> None:
    assert nextest_retries(decode_toml(text, schema=NextestConfig)) is expected


@pytest.mark.parametrize(
    ("text", "expected"),
    FrozenList((
        ("[env]\nPROPTEST_CASES = 0\n", 0),
        ('[env]\nPROPTEST_CASES = "0"\n', 0),
        ("[env]\nPROPTEST_CASES = { value = 64 }\n", 64),
        ("[env]\nOTHER = 1\n", None),
        (None, None),
    )),
)
def test_proptest_cases_accept_any_non_negative_count(
    text: str | None, expected: int | None
) -> None:
    assert proptest_cases(text) == Ok(value=expected)


@pytest.mark.parametrize("value", FrozenList(("-1", '"-1"', '"many"')))
def test_proptest_cases_reject_anything_else(value: str) -> None:
    found = proptest_cases(f"[env]\nPROPTEST_CASES = {value}\n")
    assert found == Err(
        error=Malformed(
            message="env.PROPTEST_CASES must be a non-negative integer"
        )
    )


def test_nextest_config_retries_each_flaky_test_once() -> None:
    texts = FrozenOrderedDict({
        "exceptions.toml": entry("provider_refresh_*", rule="flaky")
        + entry("src/a.rs", rule="api")
        + entry("tests::slow", rule="flaky")
    })
    junit = '[profile.default.junit]\npath = "t.xml"\n'
    assert nextest_config(excepted(texts), junit="t.xml") == (
        "[[profile.default.overrides]]\n"
        'filter = "test(#provider_refresh_*)"\n'
        "retries = 1\n"
        "[[profile.default.overrides]]\n"
        'filter = "test(#tests::slow)"\n'
        f"retries = 1\n{junit}"
    )
    assert nextest_config(load(None), junit="t.xml") == junit
