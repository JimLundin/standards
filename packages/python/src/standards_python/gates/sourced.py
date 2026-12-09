from functools import partial
from typing import Final
lazy from collections.abc import Callable, Mapping, Sequence

from checks.gates.judging import exceptions_at, read, ruled, texts
from checks.runtime.decoder import decode_toml, optional
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.schema import Malformed
lazy from checks.base.values import Outcome, Verdict
lazy from checks.plan.declaration import Context

from standards_python.rules.pyproject import Pyproject

PYPROJECT: Final = "pyproject.toml"

type SourceJudge = Callable[[str, Sequence[str]], Outcome]
type Sources = Mapping[str, str]
type Manifest = Pyproject | Malformed | None


def pyproject_at(root: str) -> Manifest:
    return optional(decode_toml, read(root, PYPROJECT), Pyproject)


def sourced(
    judge: Callable[[Sources, Exceptions], Outcome],
    root: str,
    files: Sequence[str],
) -> Outcome:
    return judge(texts(root, files), exceptions_at(root))


def manifested(
    judge: Callable[[Manifest, Sources, Exceptions], Outcome],
    root: str,
    files: Sequence[str],
) -> Outcome:
    return judge(pyproject_at(root), texts(root, files), exceptions_at(root))


def checked(
    check: str,
    judge: SourceJudge,
    files: Sequence[str],
    context: Context,
    _: Sequence[str],
) -> Verdict:
    return ruled(context, check, partial(judge, context.project, files))
