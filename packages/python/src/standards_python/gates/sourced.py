from dataclasses import replace
from functools import partial
from typing import Final, Protocol, Unpack
lazy from collections.abc import Mapping, Sequence

from checks.base.exceptions import Exceptions
from checks.gates.judging import exceptions_at, read, ruled, texts
from checks.runtime.decoder import decode_toml, optional
lazy from checks.base.schema import Malformed
lazy from checks.base.values import Outcome, Verdict
lazy from checks.plan.declaration import Context, Selected

from standards_python.rules.pyproject import Pyproject, skipped_rules

PYPROJECT: Final = "pyproject.toml"

type Sources = Mapping[str, str]


class SourceJudge(Protocol):
    @staticmethod
    def __call__(context: Context, /, *, files: Sequence[str]) -> Outcome: ...


class SourcesJudge(Protocol):
    @staticmethod
    def __call__(sources: Sources, /, *, exceptions: Exceptions) -> Outcome: ...


type Manifest = Pyproject | Malformed | None


def pyproject_at(root: str) -> Manifest:
    return optional(
        decode_toml, text=read(root, path=PYPROJECT), schema=Pyproject
    )


def declared_exceptions(root: str) -> Exceptions:
    return replace(
        exceptions_at(root), skipped=skipped_rules(pyproject_at(root))
    )


def sourced(
    context: Context, *, files: Sequence[str], judge: SourcesJudge
) -> Outcome:
    root = context.project
    return judge(texts(root, paths=files), exceptions=declared_exceptions(root))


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
