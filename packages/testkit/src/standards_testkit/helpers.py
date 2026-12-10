import os
from dataclasses import replace
from json import dumps
from os import defpath, devnull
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
from checks.cli import files_of, languages
from checks.plan import command_checks
from checks.plan.command_checks import ChecksDocument, CommandChecks
from checks.plan.declaration import Command
from checks.plan.results import CheckLine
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
FIXTURE: Final = "fixture"
FIXTURE_EMAIL: Final = "fixture@example.com"
STANDARDS: Final = next(
    folder
    for folder in Path(__file__).resolve().parents
    if (folder / "tools.env").is_file()
)


def git_environment(path: str = defpath) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict({
        "PATH": path,
        "GIT_CONFIG_GLOBAL": devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": FIXTURE,
        "GIT_AUTHOR_EMAIL": FIXTURE_EMAIL,
        "GIT_COMMITTER_NAME": FIXTURE,
        "GIT_COMMITTER_EMAIL": FIXTURE_EMAIL,
    })


GIT: Final = git_environment()


@final
@record
class PartRun:
    status: int
    checks: FrozenList[CheckLine]
    output: str

    def outcome(self, check: str) -> FrozenList[str]:
        return FrozenList(
            result.status for result in self.checks if result.check == check
        )

    def log(self, check: str) -> str:
        (result,) = (found for found in self.checks if found.check == check)
        log = result.logged.log if result.logged else ""
        return Path(log).read_text(encoding="utf-8")


def run_part(
    language: str,
    *checks: str,
    project: Path,
    mode: str = "run",
    environment: Mapping[str, str] | None = None,
) -> PartRun:
    named = ", ".join(f'"{check}"' for check in checks)
    declared = f'language = "{language}"\npath = "{project.name}"\n'
    _ = (project.parent / command_checks.CHECKS_TOML).write_text(
        f"[[part]]\n{declared}checks = [{named}]\n", encoding="utf-8"
    )
    output = project.parent / f"{project.name}.out"
    status = logged(
        SUBPROCESSES,
        command=Command(
            argv=FrozenList((executable, "-m", "checks", mode)),
            env=FrozenOrderedDict({
                **os.environ,
                **git_environment(os.environ.get("PATH", defpath)),
                **(environment or EMPTY_MAPPING),
            }),
            cwd=str(project.parent),
        ),
        log=str(output),
    )
    text = output.read_text(encoding="utf-8")
    return PartRun(
        status=status,
        checks=FrozenList(
            decode_json(line, schema=CheckLine)
            for line in text.splitlines()
            if line.endswith('"record":"check"}')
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


def load_command_checks(
    text: str | None, *, language: str, packages: Sequence[str] | None
) -> CommandChecks:
    return command_checks.load(
        optional(decoder.decode_toml, text=text, schema=ChecksDocument),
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
LANGUAGES: Final = files_of(languages())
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
