from datetime import date
lazy from collections.abc import Sequence

import pytest
from ordered.types import FrozenList

from checks.core.clippy import (
    CLIPPY,
    PLAIN,
    POINTERS,
    ClippyConfig,
    clippy_config,
    request,
)
from checks.core.clippy import run as execute
from checks.core.values import Inputs, InvalidInputError, Request, accepted
from tests.helpers import inputs, known, ran, reads
lazy from checks.core.values import Outcome


def clippy_of(text: str) -> ClippyConfig:
    return clippy_config(accepted(known(CLIPPY, text), CLIPPY, text))


def run(arguments: Sequence[str], given: Inputs) -> Outcome:
    return ran(request, execute, arguments, given)


def test_the_core_config_adds_the_pointers_to_the_base() -> None:
    base = 'msrv = "1.90"\ndisallowed-types = ["core::cell::Cell", "alloc::boxed::Box", { path = "alloc::rc::Rc", reason = "mine" }]\n'
    arguments = ("c.toml", "standard.toml", "out.toml", "core")
    assert reads(request(arguments, Inputs())) == Request(
        FrozenList(("c.toml", "standard.toml"))
    )
    written = run(arguments, inputs({"c.toml": base})).writes.get(
        "out.toml", ""
    )
    config = clippy_of(written)
    assert config.settings.get("msrv") == "1.90"
    assert [ban.setting() for ban in config.disallowed_types] == [
        "core::cell::Cell",
        "alloc::boxed::Box",
        {"path": "alloc::rc::Rc", "reason": "mine"},
        *(
            {"path": pointer, "reason": PLAIN}
            for pointer in POINTERS
            if pointer not in {"alloc::rc::Rc", "alloc::boxed::Box"}
        ),
    ]
    fresh = clippy_of(run(arguments, Inputs()).writes.get("out.toml", ""))
    assert [ban.setting() for ban in fresh.disallowed_types] == [
        {"path": pointer, "reason": PLAIN} for pointer in POINTERS
    ]


def test_workspace_clippy_keeps_the_standard_bans_alongside_project_settings() -> (
    None
):
    arguments = ("c.toml", "standard.toml", "out.toml", "lint")
    written = run(
        arguments,
        inputs({
            "c.toml": (
                'msrv = "1.90"\n'
                'disallowed-types = ["project::Record", "serde_json::Value"]\n'
                "[custom]\n\u0022date ü\u0022 = 2026-11-30\n"
            ),
            "standard.toml": (
                'disallowed-types = [{ path = "serde_json::Value", reason = "typed payloads" }]\n'
                'disallowed-macros = ["serde_json::json"]\n'
                'disallowed-methods = ["serde_json::to_value"]\n'
            ),
        }),
    ).writes.get("out.toml", "")
    config = clippy_of(written)
    assert config.settings == {
        "msrv": "1.90",
        "custom": {"date ü": date(2026, 11, 30)},
    }
    assert [ban.setting() for ban in config.disallowed_types] == [
        {"path": "serde_json::Value", "reason": "typed payloads"},
        "project::Record",
    ]
    assert [ban.path for ban in config.disallowed_macros] == [
        "serde_json::json"
    ]
    assert [ban.path for ban in config.disallowed_methods] == [
        "serde_json::to_value"
    ]


@pytest.mark.parametrize(
    "setting", ['"serde_json::Value"', '[{ reason = "typed payloads" }]']
)
def test_clippy_rejects_malformed_standard_bans(setting: str) -> None:
    with pytest.raises(InvalidInputError, match="disallowed-types"):
        _ = clippy_of(f"disallowed-types = {setting}")
