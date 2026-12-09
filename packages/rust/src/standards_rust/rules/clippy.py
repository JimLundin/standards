from collections.abc import Sequence
from typing import Final, NotRequired, TypedDict, final

import tomli_w
from checks.base.schema import Malformed, Schema, TomlValue, valid
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.records import record

POINTERS: Final = FrozenList((
    "alloc::boxed::Box",
    "alloc::rc::Rc",
    "alloc::rc::Weak",
    "alloc::sync::Arc",
    "alloc::sync::Weak",
))
KEEP_PLAIN: Final = (
    "keep a recursive type's parts in a `Vec` and refer to them by index"
)
PLAIN: Final = f"the core holds plain values; fix: {KEEP_PLAIN}"
BAN_KEYS: Final = FrozenList((
    "disallowed-types",
    "disallowed-methods",
    "disallowed-macros",
))


BanOptions: Final = TypedDict(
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

ClippyPayload: Final = TypedDict(
    "ClippyPayload",
    {
        "disallowed-types": Sequence[BanSetting],
        "disallowed-methods": Sequence[BanSetting],
        "disallowed-macros": Sequence[BanSetting],
    },
    total=False,
    extra_items=TomlValue,
)


@final
@record
class ClippyBan:
    path: str
    options: FrozenOrderedDict[str, TomlValue]

    def setting(self) -> FrozenOrderedDict[str, TomlValue] | str:
        return (
            FrozenOrderedDict({"path": self.path, **self.options})
            if self.options
            else self.path
        )


@final
@record
class ClippyConfig:
    disallowed_types: FrozenList[ClippyBan]
    disallowed_methods: FrozenList[ClippyBan]
    disallowed_macros: FrozenList[ClippyBan]
    settings: FrozenOrderedDict[str, TomlValue | Sequence[BanSetting]]


def ban(value: BanSetting) -> ClippyBan:
    if isinstance(value, str):
        return ClippyBan(path=value, options=FrozenOrderedDict())
    return ClippyBan(
        path=value.get("path"),
        options=FrozenOrderedDict(
            (key, option) for key, option in value.items() if key != "path"
        ),
    )


CLIPPY: Final[Schema[ClippyPayload]] = Schema(name="ClippyPayload", form="toml")


def clippy_config(document: ClippyPayload | Malformed) -> ClippyConfig:
    raw = valid(document)
    return ClippyConfig(
        disallowed_types=FrozenList(map(ban, raw.get("disallowed-types", ()))),
        disallowed_methods=FrozenList(
            map(ban, raw.get("disallowed-methods", ()))
        ),
        disallowed_macros=FrozenList(
            map(ban, raw.get("disallowed-macros", ()))
        ),
        settings=FrozenOrderedDict(
            (key, value) for key, value in raw.items() if key not in BAN_KEYS
        ),
    )


def merged_bans(
    base: Sequence[ClippyBan], *, standard: Sequence[ClippyBan]
) -> FrozenList[ClippyBan]:
    paths = FrozenList(item.path for item in standard)
    return FrozenList((
        *standard,
        *(item for item in base if item.path not in paths),
    ))


def ban_settings(
    bans: Sequence[ClippyBan],
) -> FrozenList[FrozenOrderedDict[str, TomlValue] | str]:
    return FrozenList(item.setting() for item in bans)


def rendered(base: ClippyConfig, *, standard: ClippyConfig, core: bool) -> str:
    types = merged_bans(
        base.disallowed_types, standard=standard.disallowed_types
    )
    known = FrozenList(item.path for item in types)
    pointers = FrozenList(
        ClippyBan(path=pointer, options=FrozenOrderedDict({"reason": PLAIN}))
        for pointer in POINTERS
        if core and pointer not in known
    )
    merged = FrozenOrderedDict({
        **base.settings,
        **standard.settings,
        "disallowed-types": ban_settings((*types, *pointers)),
        "disallowed-methods": ban_settings(
            merged_bans(
                base.disallowed_methods, standard=standard.disallowed_methods
            )
        ),
        "disallowed-macros": ban_settings(
            merged_bans(
                base.disallowed_macros, standard=standard.disallowed_macros
            )
        ),
    })
    return tomli_w.dumps(merged)
