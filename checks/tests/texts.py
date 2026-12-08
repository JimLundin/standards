from functools import partial
lazy from collections.abc import Callable, Mapping, Sequence

from ordered.types import FrozenOrderedDict
from standards_python.gates import python as python_gate
from standards_rust.gates import rust as rust_gate
from standards_typescript.gates import typescript as typescript_gate
lazy from ordered.types import FrozenList

from checks.base.values import required
from checks.gates.shared import standard_run, standard_wanted
from checks.rules.repository import shell, workflows
from checks.runtime import schemas
from checks.runtime.decoder import decode_json, optional
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.schema import Records, Wanted
lazy from checks.base.values import Outcome
lazy from checks.rules.repository.policy import Policy

POLICY_KINDS = python_gate.KINDS | rust_gate.KINDS | typescript_gate.KINDS
POLICIES = FrozenOrderedDict({
    "python": python_gate.STANDARD_POLICY,
    "rust": rust_gate.STANDARD_POLICY,
    "typescript": typescript_gate.STANDARD_POLICY,
})


def known(wanted: Sequence[Wanted]) -> Records:
    return schemas.known(schemas.KINDS, wanted)


def staged(want: Callable[[Records], Sequence[Wanted]]) -> Records:
    return schemas.staged(schemas.KINDS, want)


def policy_run(asked: Policy, texts: Mapping[str, str]) -> Outcome:
    standard = required(POLICIES, asked.language)
    held = schemas.staged(
        POLICY_KINDS, partial(standard_wanted, asked, standard, texts)
    )
    return standard_run(asked, standard, texts, held)


def workflows_run(
    errors: str, exceptions: Exceptions, files: Mapping[str, str] | None = None
) -> Outcome:
    given = files or {}
    return workflows.run(
        errors, given, exceptions, known(workflows.wanted(errors, given))
    )


def exclusions(text: str | None) -> FrozenList[str] | None:
    return shell.exclusions(optional(decode_json, text, Sequence[str]))
