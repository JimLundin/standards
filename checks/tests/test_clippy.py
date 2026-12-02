from datetime import date

import pytest
from ordered import FrozenList

from checks.base.decoding import DecodeError
from checks.base.values import Inputs, Request
from checks.rules.rust.clippy import (
    PLAIN,
    POINTERS,
    clippy_config,
    request,
    run,
)
from tests.helpers import inputs


def test_the_core_config_adds_the_pointers_to_the_base() -> None:
    base = 'msrv = "1.90"\ndisallowed-types = ["core::cell::Cell", "alloc::boxed::Box", { path = "alloc::rc::Rc", reason = "mine" }]\n'
    arguments = ("c.toml", "standard.toml", "out.toml", "core")
    assert request(arguments, Inputs()) == Request(
        FrozenList(("c.toml", "standard.toml"))
    )
    written = run(arguments, inputs({"c.toml": base})).writes.get(
        "out.toml", ""
    )
    config = clippy_config(written)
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
    fresh = clippy_config(run(arguments, Inputs()).writes.get("out.toml", ""))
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
    config = clippy_config(written)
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
    with pytest.raises(DecodeError, match="disallowed-types"):
        _ = clippy_config(f"disallowed-types = {setting}")
