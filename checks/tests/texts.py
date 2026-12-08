lazy from collections.abc import Callable, Mapping, Sequence

lazy from ordered.types import FrozenList

from checks.rules.repository import shell, workflows
from checks.runtime import schemas
from checks.runtime.decoder import decode_json, optional
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.schema import Records, Wanted
lazy from checks.base.values import Outcome


def known(wanted: Sequence[Wanted]) -> Records:
    return schemas.known(schemas.KINDS, wanted)


def staged(want: Callable[[Records], Sequence[Wanted]]) -> Records:
    return schemas.staged(schemas.KINDS, want)


def workflows_run(
    errors: str, exceptions: Exceptions, files: Mapping[str, str] | None = None
) -> Outcome:
    given = files or {}
    return workflows.run(
        errors, given, exceptions, known(workflows.wanted(errors, given))
    )


def exclusions(text: str | None) -> FrozenList[str] | None:
    return shell.exclusions(optional(decode_json, text, Sequence[str]))
