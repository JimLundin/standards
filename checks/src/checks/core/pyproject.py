from collections.abc import Mapping, Sequence
from typing import TypedDict

from pydantic import BaseModel, Field

from checks.core.decoding import DecodeError, TomlValue, decode_toml


class BannedApiEntry(TypedDict):
    msg: str


TidyImports = TypedDict(
    "TidyImports", {"banned-api": Mapping[str, BannedApiEntry]}, total=False
)
RuffLint = TypedDict(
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
Ruff = TypedDict(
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
    contracts: Sequence[ImportContract] = ()


class PythonTools(BaseModel, frozen=True):
    ruff: Ruff = Field(default_factory=Ruff)
    basedpyright: Basedpyright | None = None
    pytest: Pytest = Field(default_factory=Pytest)
    mutmut: Mutmut = Field(default_factory=Mutmut)
    importlinter: ImportLinter = Field(default_factory=ImportLinter)
    vulture: Mapping[str, TomlValue] | None = None


class Pyproject(BaseModel, frozen=True):
    tool: PythonTools = Field(default_factory=PythonTools)


def load_pyproject(
    text: str | None, *, path: str = "pyproject.toml"
) -> Pyproject:
    if text is None:
        return Pyproject()
    try:
        return decode_toml(text, Pyproject)
    except DecodeError as error:
        msg = f"{path}: {error}"
        raise DecodeError(msg) from error
