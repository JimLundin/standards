import os
from dataclasses import dataclass
from pathlib import Path
from sys import executable
from typing import Final, final
lazy from collections.abc import Collection, Mapping, Sequence

from checks.base.exceptions import EXCEPTIONS, ExceptionDocument
from checks.base.exceptions import load as load_exceptions
from checks.base.package_json import PackageManifest
from checks.base.schema import Malformed, valid
from checks.plan import suites
from checks.plan.declaration import Command
from checks.plan.results import UnitResult
from checks.plan.suites import SuiteDocument, Suites
from checks.runtime import decoder
from checks.runtime.decoder import optional
from checks.runtime.process import SUBPROCESSES, logged
from ordered.types import FrozenList, FrozenOrderedDict

from standards_testkit.worktrees import tracked_project
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.values import Outcome

NO_ENVIRONMENT: Final = FrozenOrderedDict[str, str]()
STANDARDS: Final = next(
    folder
    for folder in Path(__file__).resolve().parents
    if (folder / "tools.env").is_file()
)


@final
@dataclass(frozen=True, slots=True)
class Gated:
    status: int
    units: FrozenList[UnitResult]
    output: str

    def outcome(self, unit: str) -> FrozenList[str]:
        return FrozenList(
            result.status for result in self.units if result.unit == unit
        )

    def log(self, unit: str) -> str:
        (result,) = (found for found in self.units if found.unit == unit)
        return Path(result.log or "").read_text(encoding="utf-8")


def gated(
    language: str,
    project: Path,
    *checks: str,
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
        Command(
            FrozenList((executable, "-m", "checks", mode)),
            FrozenOrderedDict({**os.environ, **(environment or {})}),
            str(project.parent),
        ),
        str(output),
    )
    text = output.read_text(encoding="utf-8")
    return Gated(
        status,
        FrozenList(
            decode_json(line, UnitResult)
            for line in text.splitlines()
            if line.endswith('"record":"unit"}')
        ),
        text,
    )


def entry(path: str, rule: str, reason: str = "r") -> str:
    return f'[[exception]]\npath = "{path}"\nrule = "{rule}"\nreason = "{reason}"\n'


def unnamed(
    language: str,
    root: Path,
    files: Mapping[str, str],
    rules: Collection[str],
) -> FrozenList[str]:
    project = tracked_project(root, files)
    (result,) = gated(language, project, "rules").units
    return FrozenList(
        f"{found.path}:{found.line}: {found.rule}"
        for found in result.findings
        if found.rule in rules or found.path == EXCEPTIONS
    )


def load(text: str | None) -> Exceptions:
    return load_exceptions(
        optional(decoder.decode_toml, text, ExceptionDocument)
    )


def load_suites(
    text: str | None,
    language: str,
    packages: Sequence[str] | None,
    pinned: Sequence[str] = (),
) -> Suites:
    return suites.load(
        optional(decoder.decode_toml, text, SuiteDocument),
        language,
        packages,
        pinned,
    )


def decode_json[T](text: str, schema: type[T]) -> T:
    return valid(decoder.decode_json(text, schema))


def decode_jsonc[T](text: str, schema: type[T]) -> T:
    return valid(decoder.decode_jsonc(text, schema))


def decode_toml[T](text: str, schema: type[T]) -> T:
    return valid(decoder.decode_toml(text, schema))


def manifests(
    texts: Mapping[str, str],
) -> FrozenOrderedDict[str, PackageManifest | Malformed]:
    return FrozenOrderedDict(
        (path, decoder.decode_json(text, PackageManifest))
        for path, text in texts.items()
    )


def excepted(texts: Mapping[str, str]) -> Exceptions:
    return load(texts.get(EXCEPTIONS))


def lines(outcome: Outcome) -> FrozenList[str]:
    return outcome.lines


def exception_document(
    text: str | None,
) -> ExceptionDocument | Malformed | None:
    return optional(decoder.decode_toml, text, ExceptionDocument)
