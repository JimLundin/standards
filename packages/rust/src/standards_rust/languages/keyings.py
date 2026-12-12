from typing import Final

from checks.base.exceptions import EXCEPTIONS
from checks.plan.reads import (
    TYPED,
    AtRoot,
    Body,
    Claims,
    Config,
    Corpus,
    DependencyClosure,
    FieldKeyed,
    Grain,
    LockedImports,
    ModuleBody,
    Nearest,
    Reading,
    Signatures,
    setting_path,
)
from librarian.core.settings import ConfigKey
from librarian.core.tree import Segment
from std.collections import FrozenList
lazy from checks.plan.reads import ConfigFile

CARGO: Final = Nearest(name=Segment("Cargo.toml"))
WORKSPACE: Final = AtRoot(name=Segment("Cargo.toml"))


def whole(file: ConfigFile) -> Config:
    return Config(file=file, under=setting_path(), without=FrozenList())


def under(file: ConfigFile, *names: str) -> Config:
    return Config(file=file, under=setting_path(*names), without=FrozenList())


TOOLCHAIN: Final = whole(Nearest(name=Segment("rust-toolchain.toml")))
EDITION: Final = FrozenList[Reading]((
    under(CARGO, "package", "edition"),
    under(WORKSPACE, "workspace", "package", "edition"),
    TOOLCHAIN,
))
COMPILED: Final = FrozenList[Reading]((
    Body(),
    ModuleBody(),
    Signatures(kinds=TYPED),
    LockedImports(),
    under(CARGO, "features"),
    *EDITION,
))
LINTS: Final = FrozenList[Reading]((
    under(CARGO, "lints"),
    under(WORKSPACE, "workspace", "lints"),
    whole(AtRoot(name=Segment("clippy.toml"))),
    whole(AtRoot(name=Segment(".clippy.toml"))),
))
LAYER: Final = under(CARGO, "package", "metadata", "standards")
EXCEPTED: Final = FieldKeyed(
    file=Nearest(name=Segment(EXCEPTIONS)),
    under=setting_path("exception"),
    field=ConfigKey("path"),
)

FORMAT: Final = Claims(
    grain=Grain.FILE,
    readings=FrozenList((
        Body(),
        whole(Nearest(name=Segment("rustfmt.toml"))),
        whole(Nearest(name=Segment(".rustfmt.toml"))),
        *EDITION,
    )),
)
LINT: Final = Claims(
    grain=Grain.SYMBOL, readings=FrozenList((*COMPILED, *LINTS))
)
CORE: Final = Claims(
    grain=Grain.SYMBOL,
    readings=FrozenList((*COMPILED, *LINTS, LAYER, EXCEPTED)),
)
API: Final = Claims(
    grain=Grain.SYMBOL, readings=FrozenList((*COMPILED, LAYER, EXCEPTED))
)
CRATES: Final = Corpus(
    readings=FrozenList((
        Body(),
        DependencyClosure(),
        LockedImports(),
        TOOLCHAIN,
    ))
)
