from dataclasses import dataclass
from enum import Enum
from typing import Final, final
lazy from collections.abc import Iterator, Sequence

from checks.base.sides import side_of
from checks.base.stale import Finding as ExceptionFinding
from checks.base.stale import reported, stale_exceptions
from checks.base.values import Finding as Reported
from checks.base.values import Outcome, required
from ordered.types import FrozenList, FrozenOrderedDict
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.schema import Records

from standards_typescript.rules.catalog import UNUSED_MEMBERS
from standards_typescript.rules.typescript_measure import (
    members,
    records,
    references,
)
lazy from standards_typescript.rules.typescript_measure import Member, Record


class Use(Enum):
    PRODUCTION = "production"
    TESTS = "tests"
    NONE = "none"


KINDS: Final = FrozenOrderedDict({
    "class": "public class member",
    "interface": "interface property",
    "object": "property of an exported object",
})


@final
@dataclass(frozen=True, slots=True)
class Finding:
    path: str
    line: int
    message: str
    rule: str

    def reported(self) -> Reported:
        return Reported(self.rule, self.message, self.path, self.line)


def production(members: Sequence[Member]) -> FrozenList[Member]:
    found = FrozenOrderedDict(
        ((member.path, member.member), member)
        for member in reversed(members)
        if side_of(member.path) != "tests"
    )
    return FrozenList(reversed(found.values()))


def use_of(paths: Sequence[str]) -> Use:
    if any(side_of(path) != "tests" for path in paths):
        return Use.PRODUCTION
    return Use.TESTS if paths else Use.NONE


def rule_of(member: Member) -> str:
    return f"{UNUSED_MEMBERS}:{member.member}"


def message(member: Member, use: Use) -> str:
    kind = required(KINDS, member.kind)
    name = f"`{member.member}`"
    exception = f"an `{rule_of(member)}` exception with its reason"
    users = "only tests use it" if use is Use.TESTS else "no code uses it"
    return (
        f"{name} is a {kind}, but {users}; fix: delete it, or, if code"
        f" outside the project reads it, {exception}"
    )


def referenced(
    items: Sequence[Record],
) -> FrozenOrderedDict[tuple[str, str], FrozenList[str]]:
    found: dict[tuple[str, str], list[str]] = {}
    for item in references(items):
        found.setdefault((item.path, item.member), []).append(item.reference)
    return FrozenOrderedDict(
        (key, FrozenList(paths)) for key, paths in found.items()
    )


def member_findings(items: Sequence[Record]) -> Iterator[Finding]:
    uses = referenced(items)
    for member in production(members(items)):
        use = use_of(uses.get((member.path, member.member), FrozenList()))
        if use is not Use.PRODUCTION:
            yield Finding(
                member.path, member.line, message(member, use), rule_of(member)
            )


def findings(items: Sequence[Record]) -> FrozenList[Finding]:
    return FrozenList(
        sorted(
            member_findings(items),
            key=lambda found: (found.path, found.line, found.rule),
        )
    )


def run(text: str, exceptions: Exceptions, known: Records) -> Outcome:
    found = findings(records(text, known))
    stale = stale_exceptions(
        FrozenList(
            entry
            for entry in exceptions.entries
            if entry.rule.startswith(f"{UNUSED_MEMBERS}:")
        ),
        FrozenList(
            ExceptionFinding(finding.path, finding.rule) for finding in found
        ),
    )
    return reported(
        FrozenList(
            finding.reported()
            for finding in found
            if not exceptions.covers(finding.rule, finding.path)
        ),
        stale,
    )
