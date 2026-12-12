from functools import partial
from typing import Final

from checks.base.exceptions import EXCEPTIONS, NAMES
from checks.plan.reads import (
    TYPED,
    Body,
    Claims,
    Companions,
    Config,
    Corpus,
    FieldKeyed,
    Grain,
    LockedImports,
    ModuleBody,
    Nearest,
    PathKeyed,
    Reading,
    Signatures,
    Users,
    config_path,
)
from librarian.core.settings import ConfigKey
from librarian.core.tree import Segment
from std.collections import FrozenList
lazy from checks.plan.declaration import Context

from standards_python.languages import workspace

PYPROJECT: Final = Nearest(name=Segment("pyproject.toml"))
EXCEPTED_FILE: Final = Nearest(name=Segment(EXCEPTIONS))
RUFF: Final = config_path("tool", "ruff")
PER_FILE_IGNORES: Final = config_path(
    "tool", "ruff", "lint", "per-file-ignores"
)


def pyproject(*names: str) -> Config:
    return Config(
        file=PYPROJECT, under=config_path(*names), without=FrozenList()
    )


EXCEPTED: Final = FieldKeyed(
    file=EXCEPTED_FILE, under=config_path("exception"), field=ConfigKey("path")
)
NAMED: Final = pyproject("project", "name")
PURE: Final = pyproject("tool", "standards", "pure")
CONTRACTS: Final = pyproject("tool", "importlinter")

FORMAT: Final = Claims(
    grain=Grain.FILE,
    readings=FrozenList((
        Body(),
        Config(
            file=PYPROJECT,
            under=RUFF,
            without=FrozenList((config_path("tool", "ruff", "lint"),)),
        ),
    )),
)
LINT: Final = Claims(
    grain=Grain.SYMBOL,
    readings=FrozenList((
        Body(),
        ModuleBody(),
        Config(
            file=PYPROJECT,
            under=RUFF,
            without=FrozenList((
                PER_FILE_IGNORES,
                config_path("tool", "ruff", "format"),
            )),
        ),
        PathKeyed(file=PYPROJECT, under=PER_FILE_IGNORES),
        EXCEPTED,
        NAMED,
        PURE,
        CONTRACTS,
    )),
)
TYPES: Final = Claims(
    grain=Grain.SYMBOL,
    readings=FrozenList((
        Body(),
        ModuleBody(),
        Signatures(kinds=TYPED),
        LockedImports(),
        pyproject("tool", "basedpyright"),
    )),
)
UNUSED: Final = Claims(
    grain=Grain.SYMBOL,
    readings=FrozenList((
        Body(),
        Users(),
        pyproject("tool", "vulture"),
        pyproject("project", "entry-points"),
        pyproject("tool", "standards", "interfaces"),
        Config(
            file=EXCEPTED_FILE, under=config_path(NAMES), without=FrozenList()
        ),
        EXCEPTED,
    )),
)


def sourced(*readings: Reading) -> Claims:
    return Claims(
        grain=Grain.SYMBOL,
        readings=FrozenList((Body(), ModuleBody(), EXCEPTED, NAMED, *readings)),
    )


SOURCED: Final = sourced()
GUARDED: Final = sourced(CONTRACTS, pyproject("tool", "uv", "sources"))


def purity(context: Context) -> Claims:
    return sourced(
        PURE,
        CONTRACTS,
        Companions(find=partial(workspace.trusted_companions, context)),
    )


IMPORTS: Final = Corpus(readings=FrozenList((Body(),)))
