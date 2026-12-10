lazy from collections.abc import Mapping, Sequence

from checks.base.schema import EMPTY_MAPPING
from checks.rules.repository import workflows
from checks.runtime import schemas
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.schema import Records, Wanted
lazy from checks.base.values import Outcome


def known(wanted: Sequence[Wanted]) -> Records:
    return schemas.known(schemas.KINDS, wanted=wanted)


def staged(want: schemas.Want) -> Records:
    return schemas.staged(schemas.KINDS, want=want)


def workflows_run(
    errors: str, exceptions: Exceptions, files: Mapping[str, str] | None = None
) -> Outcome:
    given = files or EMPTY_MAPPING
    return workflows.run(
        errors,
        files=given,
        exceptions=exceptions,
        records=known(workflows.wanted(errors, files=given)),
    )
