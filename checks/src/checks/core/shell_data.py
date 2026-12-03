from typing import Literal

from ordered.types import FrozenList, FrozenOrderedDict

from checks.core.schema import STRINGS
from checks.core.values import (
    InvalidInputError,
    Records,
    Schema,
    Wanted,
    accepted,
)

type UnitRecord = (
    tuple[Literal["unit"], str, str, str]
    | tuple[Literal["package"], str]
    | tuple[Literal["format-file"], str, str]
    | tuple[Literal["suite"], str, str]
    | tuple[Literal["problem"], str]
)
type SideRecord = tuple[Literal["sources", "tests"], str]


UNIT_RECORDS: Schema[list[UnitRecord]] = Schema("list[UnitRecord]")
SIDE_RECORDS: Schema[list[SideRecord]] = Schema("list[SideRecord]")
PROJECTED: FrozenOrderedDict[str, Schema[object]] = FrozenOrderedDict({
    "units": UNIT_RECORDS,
    "sides": SIDE_RECORDS,
})


def paths_wanted(text: str) -> FrozenList[Wanted]:
    return FrozenList((Wanted(STRINGS, text),))


def paths(text: str, records: Records) -> FrozenList[str]:
    return FrozenList(accepted(records, STRINGS, text))


def scalar_stream(values: FrozenList[str]) -> bytes:
    if any("\0" in value for value in values):
        message = "shell values cannot contain NUL"
        raise InvalidInputError(message)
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


def side_columns(
    records: FrozenList[SideRecord],
) -> FrozenOrderedDict[str, FrozenList[str]]:
    return FrozenOrderedDict({
        "files": FrozenList(path for _, path in records),
        "sources": FrozenList(
            path for side, path in records if side == "sources"
        ),
        "tests": FrozenList(path for side, path in records if side == "tests"),
    })


def projection_wanted(kind: str, text: str) -> FrozenList[Wanted]:
    return FrozenList(
        Wanted(schema, text) for schema in (PROJECTED.get(kind),) if schema
    )


def projections(
    kind: str, text: str, known: Records
) -> FrozenOrderedDict[str, bytes]:
    match kind:
        case "units":
            records = FrozenList(accepted(known, UNIT_RECORDS, text))
            columns = unit_columns(records) | format_columns(records)
        case "sides":
            columns = side_columns(
                FrozenList(accepted(known, SIDE_RECORDS, text))
            )
        case _:
            raise InvalidInputError(kind)
    return FrozenOrderedDict(
        (name, scalar_stream(values)) for name, values in columns.items()
    )
