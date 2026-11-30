import tomllib

from checks.core.clippy import PLAIN, POINTERS, request, run, toml_value
from checks.core.values import Inputs, Request
from ordered import FrozenList, FrozenOrderedDict

from tests.helpers import inputs


def test_the_core_config_adds_the_pointers_to_the_base() -> None:
    base = 'msrv = "1.90"\ndisallowed-types = ["core::cell::Cell", "alloc::boxed::Box", { path = "alloc::rc::Rc", reason = "mine" }]\n'
    arguments = ("c.toml", "standard.toml", "out.toml", "core")
    assert request(arguments, Inputs()) == Request(
        FrozenList(("c.toml", "standard.toml"))
    )
    written = run(arguments, inputs({"c.toml": base})).writes["out.toml"]
    config = tomllib.loads(written)
    assert config["msrv"] == "1.90"
    assert config["disallowed-types"] == [
        "core::cell::Cell",
        "alloc::boxed::Box",
        {"path": "alloc::rc::Rc", "reason": "mine"},
        *(
            {"path": pointer, "reason": PLAIN}
            for pointer in POINTERS
            if pointer not in {"alloc::rc::Rc", "alloc::boxed::Box"}
        ),
    ]
    fresh = run(arguments, Inputs()).writes
    assert tomllib.loads(fresh["out.toml"])["disallowed-types"] == [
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
            ),
            "standard.toml": (
                'disallowed-types = [{ path = "serde_json::Value", reason = "typed payloads" }]\n'
                'disallowed-macros = ["serde_json::json"]\n'
                'disallowed-methods = ["serde_json::to_value"]\n'
            ),
        }),
    ).writes["out.toml"]
    assert tomllib.loads(written) == {
        "msrv": "1.90",
        "disallowed-types": [
            {"path": "serde_json::Value", "reason": "typed payloads"},
            "project::Record",
        ],
        "disallowed-macros": ["serde_json::json"],
        "disallowed-methods": ["serde_json::to_value"],
    }


def test_toml_values_round_trip() -> None:
    value: FrozenOrderedDict[str, object] = FrozenOrderedDict({
        "on": True,
        "off": False,
        "count": 3,
        "ratio": 0.5,
        "name": 'tab\t"quoted" ü',
        "emoji": "😀",
        "😀": "key",
        "empty": FrozenOrderedDict[str, object](),
        "nested": [FrozenOrderedDict[str, object]({"a": [1, 2]})],
    })
    document = f"value = {toml_value(value)}\n"
    assert tomllib.loads(document)["value"] == {
        "on": True,
        "off": False,
        "count": 3,
        "ratio": 0.5,
        "name": 'tab\t"quoted" ü',
        "emoji": "😀",
        "😀": "key",
        "empty": {},
        "nested": [{"a": [1, 2]}],
    }
