import os
from dataclasses import replace
from json import dumps
from pathlib import Path
from sys import executable
from typing import Final, assert_never, final
lazy from collections.abc import Mapping, Sequence

from checks.base import exceptions
from checks.base.exceptions import EXCEPTIONS, ExceptionDocument
from checks.base.git_index import GitFailure
from checks.base.items import ItemName
from checks.base.package_json import PackageManifest
from checks.base.schema import EMPTY_MAPPING, JsonValue, Malformed
from checks.plan import suites
from checks.plan.declaration import Command
from checks.plan.results import UnitLine
from checks.plan.suites import SuiteDocument, Suites
from checks.runtime import decoder
from checks.runtime.decoder import optional
from checks.runtime.pins import read_pins
from checks.runtime.process import SUBPROCESSES, logged
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.records import record
from standards_runtime.results import Err, Ok, Result
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.pins import PinName, Pins
lazy from checks.base.values import Outcome

NO_ENVIRONMENT: Final = FrozenOrderedDict[str, str]()
STANDARDS: Final = next(
    folder
    for folder in Path(__file__).resolve().parents
    if (folder / "tools.env").is_file()
)


@final
@record
class Gated:
    status: int
    units: FrozenList[UnitLine]
    output: str

    def outcome(self, unit: str) -> FrozenList[str]:
        return FrozenList(
            result.status for result in self.units if result.unit == unit
        )

    def log(self, unit: str) -> str:
        (result,) = (found for found in self.units if found.unit == unit)
        log = result.logged.log if result.logged else ""
        return Path(log).read_text(encoding="utf-8")


def gated(
    language: str,
    *checks: str,
    project: Path,
    mode: str = "run",
    environment: Mapping[str, str] | None = None,
) -> Gated:
    named = ", ".join(f'"{check}"' for check in checks)
    declared = f'language = "{language}"\npath = "{project.name}"\n'
    _ = (project.parent / suites.SUITES).write_text(
        f"[[part]]\n{declared}checks = [{named}]\n", encoding="utf-8"
    )
    output = project.parent / f"{project.name}.gate"
    status = logged(
        SUBPROCESSES,
        command=Command(
            argv=FrozenList((executable, "-m", "checks", mode)),
            env=FrozenOrderedDict({
                **os.environ,
                **(environment or EMPTY_MAPPING),
            }),
            cwd=str(project.parent),
        ),
        log=str(output),
    )
    text = output.read_text(encoding="utf-8")
    return Gated(
        status=status,
        units=FrozenList(
            decode_json(line, schema=UnitLine)
            for line in text.splitlines()
            if line.endswith('"record":"unit"}')
        ),
        output=text,
    )


def entry(path: str, *, rule: str, reason: str = "r") -> str:
    return f'[[exception]]\npath = "{path}"\nrule = "{rule}"\nreason = "{reason}"\n'


def dotted(name: str) -> ItemName:
    return ItemName(segments=FrozenList(name.split(".")))


def load(text: str | None) -> Exceptions:
    return exceptions.load(
        optional(decoder.decode_toml, text=text, schema=ExceptionDocument)
    )


def load_suites(
    text: str | None, *, language: str, packages: Sequence[str] | None
) -> Suites:
    return suites.load(
        optional(decoder.decode_toml, text=text, schema=SuiteDocument),
        language=language,
        packages=packages,
    )


def ok[T, E](result: Result[T, E]) -> T:
    match result:
        case Ok(value=value):
            return value
        case Err(error=error):
            raise AssertionError(error)
        case _:
            assert_never(result)


PINS: Final = ok(read_pins(STANDARDS))
NO_REPOSITORY: Final = Err(
    error=GitFailure(message="no Git repository at /outside")
)


def pinned(changed: Mapping[PinName, str], *, base: Pins = PINS) -> Pins:
    return replace(base, **changed)


def decode_json[T](text: str, *, schema: type[T]) -> T:
    return ok(decoder.decode_json(text, schema=schema))


def as_json(value: Mapping[str, object]) -> Mapping[str, JsonValue]:
    return decode_json(dumps(value, default=dict), schema=dict[str, JsonValue])


def decode_jsonc[T](text: str, *, schema: type[T]) -> T:
    return ok(decoder.decode_jsonc(text, schema=schema))


def decode_toml[T](text: str, *, schema: type[T]) -> T:
    return ok(decoder.decode_toml(text, schema=schema))


def manifests(
    texts: Mapping[str, str],
) -> FrozenOrderedDict[str, Result[PackageManifest, Malformed]]:
    return FrozenOrderedDict(
        (path, decoder.decode_json(text, schema=PackageManifest))
        for path, text in texts.items()
    )


def excepted(texts: Mapping[str, str]) -> Exceptions:
    return load(texts.get(EXCEPTIONS))


def lines(outcome: Outcome) -> FrozenList[str]:
    return outcome.lines


def exception_document(
    text: str | None,
) -> Result[ExceptionDocument, Malformed] | None:
    return optional(decoder.decode_toml, text=text, schema=ExceptionDocument)
