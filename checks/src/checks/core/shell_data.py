from typing import Literal

from ordered.types import FrozenList, FrozenOrderedDict

from checks.core.decoding import DecodeError, decode_json

type UnitRecord = (
    tuple[Literal["unit"], str, str, str]
    | tuple[Literal["package"], str]
    | tuple[Literal["format-file"], str, str]
    | tuple[Literal["suite"], str, str]
    | tuple[Literal["problem"], str]
)
type SideRecord = tuple[Literal["sources", "tests"], str]


def unit_records(text: str) -> FrozenList[UnitRecord]:
    return FrozenList(decode_json(text, list[UnitRecord]))


def side_records(text: str) -> FrozenList[SideRecord]:
    return FrozenList(decode_json(text, list[SideRecord]))


def paths(text: str) -> FrozenList[str]:
    return FrozenList(decode_json(text, list[str]))


def scalar_stream(values: FrozenList[str]) -> bytes:
    if any("\0" in value for value in values):
        message = "shell values cannot contain NUL"
        raise DecodeError(message)
    return "".join(f"{value}\0" for value in values).encode()


def unit_columns(
    records: FrozenList[UnitRecord],
) -> FrozenOrderedDict[str, FrozenList[str]]:
    checks: list[str] = []
    scopes: list[str] = []
    keys: list[str] = []
    packages: list[str] = []
    suite_names: list[str] = []
    suite_commands: list[str] = []
    problems: list[str] = []
    for record in records:
        match record:
            case ("unit", check, scope, key):
                checks.append(check)
                scopes.append(scope)
                keys.append(key)
            case ("package", name):
                packages.append(name)
            case ("suite", name, command):
                suite_names.append(name)
                suite_commands.append(command)
            case ("problem", problem):
                problems.append(problem)
            case ("format-file", _, _):
                pass
    return FrozenOrderedDict({
        "checks": FrozenList(checks),
        "scopes": FrozenList(scopes),
        "keys": FrozenList(keys),
        "packages": FrozenList(packages),
        "suite-names": FrozenList(suite_names),
        "suite-commands": FrozenList(suite_commands),
        "problems": FrozenList(problems),
    })


def format_columns(
    records: FrozenList[UnitRecord],
) -> FrozenOrderedDict[str, FrozenList[str]]:
    files: list[str] = []
    scopes: list[str] = []
    for record in records:
        match record:
            case ("format-file", path, scope):
                files.append(path)
                scopes.append(scope)
            case _:
                pass
    return FrozenOrderedDict({
        "format-files": FrozenList(files),
        "format-scopes": FrozenList(scopes),
    })


def side_columns(text: str) -> FrozenOrderedDict[str, FrozenList[str]]:
    records = side_records(text)
    return FrozenOrderedDict({
        "files": FrozenList(path for _, path in records),
        "sources": FrozenList(
            path for side, path in records if side == "sources"
        ),
        "tests": FrozenList(path for side, path in records if side == "tests"),
    })


def projections(kind: str, text: str) -> FrozenOrderedDict[str, bytes]:
    match kind:
        case "units":
            records = unit_records(text)
            columns = unit_columns(records) | format_columns(records)
        case "sides":
            columns = side_columns(text)
        case _:
            raise DecodeError(kind)
    return FrozenOrderedDict(
        (name, scalar_stream(values)) for name, values in columns.items()
    )
