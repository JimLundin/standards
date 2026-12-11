from collections.abc import Mapping, Sequence
from typing import Final, TypedDict

from checks.base.schema import Malformed, Schema, TomlValue
from pydantic import BaseModel, Field
from standards_runtime.collections import FrozenOrderedDict, FrozenOrderedSet
from standards_runtime.results import Err, Ok, Result

TidyImports: Final = TypedDict(
    "TidyImports", {"banned-api": Mapping[str, TomlValue]}, total=False
)
RuffLint: Final = TypedDict(
    "RuffLint",
    {
        "select": Sequence[str],
        "ignore": Sequence[str],
        "per-file-ignores": Mapping[str, Sequence[str]],
        "flake8-tidy-imports": TidyImports,
        "extend-ignore": Sequence[str],
        "extend-per-file-ignores": Mapping[str, Sequence[str]],
        "exclude": Sequence[str],
    },
    total=False,
)
Ruff: Final = TypedDict(
    "Ruff",
    {
        "lint": RuffLint,
        "exclude": Sequence[str],
        "extend-exclude": Sequence[str],
        "preview": bool,
    },
    total=False,
    extra_items=TomlValue,
)


class Basedpyright(TypedDict, total=False, extra_items=TomlValue):
    typeCheckingMode: str
    exclude: Sequence[str]
    ignore: Sequence[str]


class Pytest(BaseModel, frozen=True):
    addopts: Sequence[str] = ()


class Mutmut(BaseModel, frozen=True):
    do_not_mutate: Sequence[str] = ()
    only_mutate: Sequence[str] = ()
    do_not_mutate_patterns: Sequence[str] = ()
    pytest_add_cli_args: Sequence[str] = ()


class ImportContract(BaseModel, frozen=True):
    type: str = ""
    exhaustive: bool = False
    containers: Sequence[str] = ()
    layers: Sequence[str] = ()


class ImportLinter(BaseModel, frozen=True):
    root_package: str = ""
    root_packages: Sequence[str] = ()
    contracts: Sequence[ImportContract] = ()


class UvSource(BaseModel, frozen=True):
    path: str = ""
    workspace: bool = False


class Uv(BaseModel, frozen=True):
    sources: Mapping[str, UvSource | Sequence[UvSource]] = FrozenOrderedDict[
        str, UvSource | Sequence[UvSource]
    ]()


class Standards(BaseModel, frozen=True):
    interfaces: Sequence[str] = ()


class PythonTools(BaseModel, frozen=True):
    standards: Standards = Field(default_factory=Standards)
    ruff: Ruff = Field(default_factory=Ruff)
    basedpyright: Basedpyright | None = None
    pytest: Pytest = Field(default_factory=Pytest)
    mutmut: Mutmut = Field(default_factory=Mutmut)
    importlinter: ImportLinter = Field(default_factory=ImportLinter)
    vulture: Mapping[str, TomlValue] | None = None
    uv: Uv = Field(default_factory=Uv)


class Project(BaseModel, frozen=True):
    name: str = ""
    dependencies: Sequence[str] = ()
    entry_points: Mapping[str, Mapping[str, str]] = Field(
        default=FrozenOrderedDict[str, Mapping[str, str]](),
        alias="entry-points",
    )


class Pyproject(BaseModel, frozen=True):
    project: Project = Field(default_factory=Project)
    dependency_groups: Mapping[str, Sequence[str | Mapping[str, str]]] = Field(
        default=FrozenOrderedDict[str, Sequence[str | Mapping[str, str]]](),
        alias="dependency-groups",
    )
    tool: PythonTools = Field(default_factory=PythonTools)


COMPANIONS: Final = FrozenOrderedSet(("std", "standards-runtime"))
TEST_SUPPORT: Final = "standards-testkit"
COMPANION_RULES: Final = FrozenOrderedSet((
    "IMM004",
    "IMM005",
    "IMM006",
    "PUR003",
    "immutable-constructors",
    "immutable-literals",
    "no-dataclass",
    "no-fromkeys",
    "variadic-tuple",
))
PYPROJECT: Final[Schema[Pyproject]] = Schema(name="Pyproject", form="toml")


def load_pyproject(
    document: Result[Pyproject, Malformed] | None,
    *,
    path: str = "pyproject.toml",
) -> Result[Pyproject, Malformed]:
    match document:
        case None:
            return Ok(value=Pyproject())
        case Err(error=error):
            return Err(error=error.at(path))
        case _:
            return document


def skipped_rules(document: Pyproject) -> FrozenOrderedSet[str]:
    if document.project.name in COMPANIONS:
        return COMPANION_RULES
    return FrozenOrderedSet()
