from dataclasses import replace
from functools import partial
from typing import Final, Protocol, Unpack
lazy from collections.abc import Mapping, Sequence

from checks.base.exceptions import Exceptions
from checks.languages.judging import exceptions_at, read, ruled, texts
from checks.runtime.decoder import decode_toml, optional
from standards_runtime.results import Err, Ok, Result
lazy from checks.base.schema import Malformed
lazy from checks.base.values import Outcome, Verdict
lazy from checks.plan.declaration import Context, Selected

from standards_python.rules.pyproject import (
    Pyproject,
    load_pyproject,
    skipped_rules,
)

PYPROJECT: Final = "pyproject.toml"

type Sources = Mapping[str, str]


class SourceJudge(Protocol):
    @staticmethod
    def __call__(
        context: Context, /, *, files: Sequence[str]
    ) -> Result[Outcome, Malformed]: ...


class SourcesJudge(Protocol):
    @staticmethod
    def __call__(sources: Sources, /, *, exceptions: Exceptions) -> Outcome: ...


type Manifest = Result[Pyproject, Malformed] | None


def pyproject_at(root: str) -> Manifest:
    return optional(
        decode_toml, text=read(root, path=PYPROJECT), schema=Pyproject
    )


def pyproject_loaded(root: str) -> Result[Pyproject, Malformed]:
    return load_pyproject(pyproject_at(root))


def declared_exceptions(root: str) -> Result[Exceptions, Malformed]:
    loaded = pyproject_loaded(root)
    if isinstance(loaded, Err):
        return loaded
    return Ok(
        value=replace(exceptions_at(root), skipped=skipped_rules(loaded.value))
    )


def sourced(
    context: Context, *, files: Sequence[str], judge: SourcesJudge
) -> Result[Outcome, Malformed]:
    root = context.project
    declared = declared_exceptions(root)
    if isinstance(declared, Err):
        return declared
    return Ok(value=judge(texts(root, paths=files), exceptions=declared.value))


def checked(
    context: Context,
    *,
    check: str,
    judge: SourceJudge,
    files: Sequence[str],
    **_: Unpack[Selected],
) -> Verdict:
    return ruled(
        context, check=check, judge=partial(judge, context, files=files)
    )
