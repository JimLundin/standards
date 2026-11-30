from typing import TypedDict

from checks.core.decoding import DecodeError, TomlValue, decode_toml


class BannedApiEntry(TypedDict):
    msg: str


TidyImports = TypedDict(
    "TidyImports", {"banned-api": dict[str, BannedApiEntry]}, total=False
)
RuffLint = TypedDict(
    "RuffLint",
    {
        "select": list[str],
        "ignore": list[str],
        "per-file-ignores": dict[str, list[str]],
        "flake8-tidy-imports": TidyImports,
        "extend-ignore": list[str],
        "extend-per-file-ignores": dict[str, list[str]],
        "exclude": list[str],
    },
    total=False,
)
Ruff = TypedDict(
    "Ruff",
    {
        "lint": RuffLint,
        "exclude": list[str],
        "extend-exclude": list[str],
        "preview": bool,
    },
    total=False,
    extra_items=TomlValue,
)


class Basedpyright(TypedDict, total=False, extra_items=TomlValue):
    typeCheckingMode: str
    exclude: list[str]
    ignore: list[str]


class Pytest(TypedDict, total=False):
    addopts: list[str]


class Mutmut(TypedDict, total=False):
    do_not_mutate: list[str]
    only_mutate: list[str]
    do_not_mutate_patterns: list[str]
    pytest_add_cli_args: list[str]


class ImportContract(TypedDict, total=False):
    type: str
    exhaustive: bool
    containers: list[str]
    layers: list[str]


class ImportLinter(TypedDict, total=False):
    contracts: list[ImportContract]


class PythonTools(TypedDict, total=False):
    ruff: Ruff
    basedpyright: Basedpyright
    pytest: Pytest
    mutmut: Mutmut
    importlinter: ImportLinter
    vulture: dict[str, TomlValue]


class Pyproject(TypedDict, total=False):
    tool: PythonTools


def load_pyproject(
    text: str | None, *, path: str = "pyproject.toml"
) -> Pyproject:
    if text is None:
        return {}
    try:
        return decode_toml(text, Pyproject)
    except DecodeError as error:
        msg = f"{path}: {error}"
        raise DecodeError(msg) from error
