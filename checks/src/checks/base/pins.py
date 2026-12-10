from typing import Final, Literal, TypedDict, TypeIs

from standards_runtime.collections import FrozenOrderedSet

type PinName = Literal[
    "UV",
    "PYTHON",
    "NODE",
    "RUST",
    "NEXTEST",
    "SCCACHE",
    "DX",
    "CARGO_MUTANTS",
    "CARGO_MACHETE",
    "SCC",
    "RUFF",
    "BASEDPYRIGHT",
    "VULTURE",
    "IMPORT_LINTER",
    "AST_GREP",
    "OXLINT",
    "OXFMT",
    "OXLINT_TSGOLINT",
    "CLOUDFLARE_OXLINT_CONFIG",
    "TYPESCRIPT",
    "EFFECT_TSGO",
    "KNIP",
    "STRYKER",
    "VITEST",
    "EFFECT",
    "JSCPD",
    "ACTIONLINT",
    "SHELLCHECK",
]


class Pins(TypedDict, closed=True):
    UV: str
    PYTHON: str
    NODE: str
    RUST: str
    NEXTEST: str
    SCCACHE: str
    DX: str
    CARGO_MUTANTS: str
    CARGO_MACHETE: str
    SCC: str
    RUFF: str
    BASEDPYRIGHT: str
    VULTURE: str
    IMPORT_LINTER: str
    AST_GREP: str
    OXLINT: str
    OXFMT: str
    OXLINT_TSGOLINT: str
    CLOUDFLARE_OXLINT_CONFIG: str
    TYPESCRIPT: str
    EFFECT_TSGO: str
    KNIP: str
    STRYKER: str
    VITEST: str
    EFFECT: str
    JSCPD: str
    ACTIONLINT: str
    SHELLCHECK: str


PIN_NAMES: Final[FrozenOrderedSet[PinName]] = FrozenOrderedSet((
    "UV",
    "PYTHON",
    "NODE",
    "RUST",
    "NEXTEST",
    "SCCACHE",
    "DX",
    "CARGO_MUTANTS",
    "CARGO_MACHETE",
    "SCC",
    "RUFF",
    "BASEDPYRIGHT",
    "VULTURE",
    "IMPORT_LINTER",
    "AST_GREP",
    "OXLINT",
    "OXFMT",
    "OXLINT_TSGOLINT",
    "CLOUDFLARE_OXLINT_CONFIG",
    "TYPESCRIPT",
    "EFFECT_TSGO",
    "KNIP",
    "STRYKER",
    "VITEST",
    "EFFECT",
    "JSCPD",
    "ACTIONLINT",
    "SHELLCHECK",
))


def is_pin(name: str) -> TypeIs[PinName]:
    return name in PIN_NAMES


def version_of(pins: Pins, *, pin: PinName) -> str:
    return next(found for name, found in pins.items() if name == pin)
