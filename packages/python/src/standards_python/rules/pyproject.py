from collections.abc import Mapping, Sequence
from typing import Final, TypedDict

from checks.base.schema import Schema
from std.collections import FrozenOrderedSet
from std.result import Err, Ok, Result
from std.schema import Malformed, TomlValue

TidyImports: Final = TypedDict(
    "TidyImports", {"banned-api": Mapping[str, TomlValue]}, total=False
)
Pylint: Final = TypedDict(
    "Pylint", {"max-statements": int}, total=False, extra_items=TomlValue
)
RuffLint: Final = TypedDict(
    "RuffLint",
    {
        "select": Sequence[str],
        "ignore": Sequence[str],
        "per-file-ignores": Mapping[str, Sequence[str]],
        "flake8-tidy-imports": TidyImports,
        "pylint": Pylint,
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


class Pytest(TypedDict, total=False, extra_items=TomlValue):
    addopts: Sequence[str]


class Mutmut(TypedDict, total=False, extra_items=TomlValue):
    do_not_mutate: Sequence[str]
    only_mutate: Sequence[str]
    do_not_mutate_patterns: Sequence[str]
    pytest_add_cli_args: Sequence[str]


class ImportContract(TypedDict, total=False, extra_items=TomlValue):
    type: str
    exhaustive: bool
    containers: Sequence[str]
    layers: Sequence[str]


class ImportLinter(TypedDict, total=False, extra_items=TomlValue):
    root_package: str
    root_packages: Sequence[str]
    contracts: Sequence[ImportContract]


class UvSource(TypedDict, total=False, extra_items=TomlValue):
    path: str
    workspace: bool


class Uv(TypedDict, total=False, extra_items=TomlValue):
    sources: Mapping[str, UvSource | Sequence[UvSource]]


class Standards(TypedDict, total=False, extra_items=TomlValue):
    interfaces: Sequence[str]


class PythonTools(TypedDict, total=False, extra_items=TomlValue):
    standards: Standards
    ruff: Ruff
    basedpyright: Basedpyright
    pytest: Pytest
    mutmut: Mutmut
    importlinter: ImportLinter
    vulture: Mapping[str, TomlValue]
    uv: Uv


Project: Final = TypedDict(
    "Project",
    {
        "name": str,
        "dependencies": Sequence[str],
        "entry-points": Mapping[str, Mapping[str, str]],
    },
    total=False,
    extra_items=TomlValue,
)
Pyproject: Final = TypedDict(
    "Pyproject",
    {
        "project": Project,
        "dependency-groups": Mapping[str, Sequence[str | Mapping[str, str]]],
        "tool": PythonTools,
    },
    total=False,
    extra_items=TomlValue,
)


def project_of(pyproject: Pyproject) -> Project:
    return pyproject.get("project", Project())


def project_name(pyproject: Pyproject) -> str:
    return project_of(pyproject).get("name", "")


def tools_of(pyproject: Pyproject) -> PythonTools:
    return pyproject.get("tool", PythonTools())


def import_linter(tools: PythonTools) -> ImportLinter:
    return tools.get("importlinter", ImportLinter())


def import_contracts(linter: ImportLinter) -> Sequence[ImportContract]:
    return linter.get("contracts", ())


def contract_containers(contract: ImportContract) -> Sequence[str]:
    return contract.get("containers", ())


def pytest_addopts(tools: PythonTools) -> Sequence[str]:
    pytest = tools.get("pytest", Pytest())
    return pytest.get("addopts", ())


def mutmut_of(tools: PythonTools) -> Mutmut:
    return tools.get("mutmut", Mutmut())


def mutmut_cli_args(mutmut: Mutmut) -> Sequence[str]:
    return mutmut.get("pytest_add_cli_args", ())


COMPANION: Final = "std"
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
    if project_name(document) == COMPANION:
        return COMPANION_RULES
    return FrozenOrderedSet()
