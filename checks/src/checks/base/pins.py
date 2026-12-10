from annotationlib import Format
from dataclasses import asdict
from typing import Final, Literal, TypeIs, final, get_args

from standards_runtime.collections import FrozenOrderedDict, FrozenOrderedSet
from standards_runtime.records import record

from checks.base.schema import closed_record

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

PIN_NAMES: Final[FrozenOrderedSet[PinName]] = FrozenOrderedSet(
    get_args(PinName.evaluate_value(Format.VALUE))
)


def is_pin(name: str) -> TypeIs[PinName]:
    return name in PIN_NAMES


@final
@closed_record
@record
class Pins:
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

    def versions(self) -> FrozenOrderedDict[PinName, str]:
        found = asdict(self)
        return FrozenOrderedDict({pin: found[pin] for pin in PIN_NAMES})

    def version(self, pin: PinName) -> str:
        return self.versions()[pin]
