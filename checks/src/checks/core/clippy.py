from collections.abc import Sequence
from dataclasses import dataclass
from typing import NotRequired, TypedDict

import tomli_w
from ordered.types import FrozenList, FrozenOrderedDict

from checks.core.schema import TomlValue
from checks.core.values import (
    Inputs,
    Outcome,
    Request,
    Schema,
    Wanted,
    accepted,
    text,
)

POINTERS = FrozenList((
    "alloc::boxed::Box",
    "alloc::rc::Rc",
    "alloc::rc::Weak",
    "alloc::sync::Arc",
    "alloc::sync::Weak",
))
KEEP_PLAIN = (
    "keep a recursive type's parts in a `Vec` and refer to them by index"
)
PLAIN = f"the core holds plain values; fix: {KEEP_PLAIN}"
BAN_KEYS = FrozenList((
    "disallowed-types",
    "disallowed-methods",
    "disallowed-macros",
))


BanOptions = TypedDict(
    "BanOptions",
    {
        "path": str,
        "reason": NotRequired[str],
        "replacement": NotRequired[str],
        "allow-invalid": NotRequired[bool],
    },
    extra_items=TomlValue,
)


type BanSetting = str | BanOptions

ClippyPayload = TypedDict(
    "ClippyPayload",
    {
        "disallowed-types": Sequence[BanSetting],
        "disallowed-methods": Sequence[BanSetting],
        "disallowed-macros": Sequence[BanSetting],
    },
    total=False,
    extra_items=TomlValue,
)


@dataclass(frozen=True, slots=True)
class ClippyBan:
    path: str
    options: FrozenOrderedDict[str, TomlValue]

    def setting(self) -> TomlValue:
        return (
            {"path": self.path, **self.options} if self.options else self.path
        )


@dataclass(frozen=True, slots=True)
class ClippyConfig:
    disallowed_types: FrozenList[ClippyBan]
    disallowed_methods: FrozenList[ClippyBan]
    disallowed_macros: FrozenList[ClippyBan]
    settings: FrozenOrderedDict[str, TomlValue | Sequence[BanSetting]]


def ban(value: BanSetting) -> ClippyBan:
    if isinstance(value, str):
        return ClippyBan(value, FrozenOrderedDict())
    return ClippyBan(
        value.get("path"),
        FrozenOrderedDict(
            (key, option) for key, option in value.items() if key != "path"
        ),
    )


CLIPPY: Schema[ClippyPayload] = Schema("ClippyPayload", "toml")


def clippy_config(raw: ClippyPayload) -> ClippyConfig:
    return ClippyConfig(
        FrozenList(map(ban, raw.get("disallowed-types", ()))),
        FrozenList(map(ban, raw.get("disallowed-methods", ()))),
        FrozenList(map(ban, raw.get("disallowed-macros", ()))),
        FrozenOrderedDict(
            (key, value) for key, value in raw.items() if key not in BAN_KEYS
        ),
    )


def merged_bans(
    base: Sequence[ClippyBan], standard: Sequence[ClippyBan]
) -> FrozenList[ClippyBan]:
    paths = FrozenList(item.path for item in standard)
    return FrozenList((
        *standard,
        *(item for item in base if item.path not in paths),
    ))


def ban_settings(bans: Sequence[ClippyBan]) -> list[TomlValue]:
    return [item.setting() for item in bans]


def rendered(base: ClippyConfig, standard: ClippyConfig, *, core: bool) -> str:
    types = merged_bans(base.disallowed_types, standard.disallowed_types)
    known = FrozenList(item.path for item in types)
    pointers = FrozenList(
        ClippyBan(pointer, FrozenOrderedDict({"reason": PLAIN}))
        for pointer in POINTERS
        if core and pointer not in known
    )
    merged = FrozenOrderedDict({
        **base.settings,
        "disallowed-types": ban_settings((*types, *pointers)),
        "disallowed-methods": ban_settings(
            merged_bans(base.disallowed_methods, standard.disallowed_methods)
        ),
        "disallowed-macros": ban_settings(
            merged_bans(base.disallowed_macros, standard.disallowed_macros)
        ),
    })
    return tomli_w.dumps(merged)


def request(arguments: Sequence[str], inputs: Inputs) -> Request:
    base, standard, _, _ = arguments
    return Request(
        FrozenList(dict.fromkeys((base, standard))),
        wanted=FrozenList(
            Wanted(CLIPPY, text(inputs.texts, path))
            for path in (base, standard)
        ),
    )


def run(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    base, standard, written, layer = arguments
    config = rendered(
        clippy_config(
            accepted(inputs.records, CLIPPY, text(inputs.texts, base))
        ),
        clippy_config(
            accepted(inputs.records, CLIPPY, text(inputs.texts, standard))
        ),
        core=layer == "core",
    )
    return Outcome(writes=FrozenOrderedDict({written: config}))
