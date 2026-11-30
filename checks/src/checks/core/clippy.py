import json
from collections.abc import Sequence
from dataclasses import dataclass

from ordered import FrozenList, FrozenOrderedDict

from checks.core.values import (
    Inputs,
    Outcome,
    Request,
    entries,
    is_table,
    parse_toml,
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
UNESCAPED_TOML_BASIC_STRING = json.JSONEncoder(ensure_ascii=False)


@dataclass(frozen=True, slots=True)
class ClippyBan:
    path: str
    options: FrozenOrderedDict[str, object]

    def setting(self) -> str | FrozenOrderedDict[str, object]:
        return (
            FrozenOrderedDict({"path": self.path, **self.options})
            if self.options
            else self.path
        )


@dataclass(frozen=True, slots=True)
class ClippyConfig:
    disallowed_types: FrozenList[ClippyBan]
    disallowed_methods: FrozenList[ClippyBan]
    disallowed_macros: FrozenList[ClippyBan]
    settings: FrozenOrderedDict[str, object]


def ban(value: object) -> ClippyBan:
    if isinstance(value, str):
        return ClippyBan(value, FrozenOrderedDict())
    if is_table(value) and isinstance(path := value.get("path"), str):
        return ClippyBan(
            path,
            FrozenOrderedDict(
                (key, item) for key, item in value.items() if key != "path"
            ),
        )
    message = "Clippy bans require a path"
    raise ValueError(message)


def clippy_config(source: str) -> ClippyConfig:
    raw = parse_toml(source)
    return ClippyConfig(
        FrozenList(map(ban, entries(raw.get("disallowed-types")))),
        FrozenList(map(ban, entries(raw.get("disallowed-methods")))),
        FrozenList(map(ban, entries(raw.get("disallowed-macros")))),
        FrozenOrderedDict(
            (key, value)
            for key, value in raw.items()
            if key
            not in {
                "disallowed-types",
                "disallowed-methods",
                "disallowed-macros",
            }
        ),
    )


def toml_value(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return repr(value)
    if is_table(value):
        pairs = ", ".join(
            f"{UNESCAPED_TOML_BASIC_STRING.encode(key)} = {toml_value(item)}"
            for key, item in value.items()
        )
        return f"{{ {pairs} }}"
    if isinstance(value, Sequence) and not isinstance(value, str):
        return f"[{', '.join(toml_value(item) for item in value)}]"
    return UNESCAPED_TOML_BASIC_STRING.encode(str(value))


def merged_bans(
    base: Sequence[ClippyBan], standard: Sequence[ClippyBan]
) -> FrozenList[ClippyBan]:
    paths = FrozenList(item.path for item in standard)
    return FrozenList((
        *standard,
        *(item for item in base if item.path not in paths),
    ))


def ban_settings(
    bans: Sequence[ClippyBan],
) -> FrozenList[str | FrozenOrderedDict[str, object]]:
    return FrozenList(item.setting() for item in bans)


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
    return "".join(
        f"{json.dumps(key)} = {toml_value(value)}\n"
        for key, value in merged.items()
    )


def request(arguments: Sequence[str], _inputs: Inputs) -> Request:
    return Request(FrozenList(dict.fromkeys(arguments[:2])))


def run(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    base, standard, written, layer = arguments
    config = rendered(
        clippy_config(inputs.texts.get(base, "")),
        clippy_config(inputs.texts.get(standard, "")),
        core=layer == "core",
    )
    return Outcome(writes=FrozenOrderedDict({written: config}))
