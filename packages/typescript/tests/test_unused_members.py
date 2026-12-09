import json
from typing import Final
lazy from collections.abc import Mapping, Sequence

import pytest
from checks.base.values import Finding, required
from ordered.types import FrozenList
from standards_testkit.fixes import assert_findings_name_the_fix
from standards_testkit.helpers import entry, excepted
lazy from checks.base.values import Outcome

from standards_typescript.rules import unused_members
from tests.texts import measures_known

RECORDS: Final = "measure.jsonl"
SOURCE: Final = "packages/core/src/a.ts"
OTHER: Final = "packages/core/src/b.ts"
TEST: Final = "packages/core/src/a.test.ts"
FIXTURE: Final = "packages/core/test/project.ts"
FIX: Final = "fix: delete it, or, if code outside the project reads it"


def member(
    name: str,
    kind: str,
    references: Sequence[str],
    line: int = 1,
    path: str = SOURCE,
) -> str:
    declared = json.dumps({
        "character": 2,
        "kind": kind,
        "layer": "core",
        "line": line,
        "member": name,
        "path": path,
        "root": "packages/core",
    })
    return "\n".join((
        declared,
        *(
            json.dumps({"member": name, "path": path, "reference": reference})
            for reference in references
        ),
    ))


def run(texts: Mapping[str, str]) -> Outcome:
    measures = required(texts, RECORDS)
    return unused_members.run(
        measures, excepted(texts), measures_known(measures)
    )


def finding(name: str, kind: str, users: str, line: int) -> str:
    return (
        f"{SOURCE}:{line}: `{name}` is a {kind}, but {users}; {FIX}, an"
        f" `unused-members:{name}` exception with its reason"
    )


PLANTED: Final = "\n".join((
    member("Runner.run", "class", (OTHER,), 1),
    member("Runner.check", "class", (TEST,), 2),
    member("Runner.stop", "class", (), 3),
    member("Shape.size", "interface", (OTHER, TEST), 4),
    member("Shape.tested", "interface", (TEST, FIXTURE), 5),
    member("Shape.color", "interface", (), 6),
    member("table.used", "object", (SOURCE,), 7),
    member("table.tested", "object", (TEST,), 8),
    member("table.unused", "object", (), 9),
))


def test_each_kind_is_reported_when_only_tests_or_nothing_uses_it() -> None:
    outcome = run({RECORDS: PLANTED})
    assert outcome.lines == FrozenList((
        finding("Runner.check", "public class member", "only tests use it", 2),
        finding("Runner.stop", "public class member", "no code uses it", 3),
        finding("Shape.tested", "interface property", "only tests use it", 5),
        finding("Shape.color", "interface property", "no code uses it", 6),
        finding(
            "table.tested",
            "property of an exported object",
            "only tests use it",
            8,
        ),
        finding(
            "table.unused",
            "property of an exported object",
            "no code uses it",
            9,
        ),
        "Found 6 issues",
    ))
    assert outcome.status == 1
    first, *_ = outcome.findings
    assert first == Finding(
        "unused-members:Runner.check",
        (
            "`Runner.check` is a public class member, but only tests use"
            f" it; {FIX}, an `unused-members:Runner.check` exception with"
            " its reason"
        ),
        SOURCE,
        2,
    )
    assert_findings_name_the_fix(outcome)


@pytest.mark.parametrize("path", [TEST, FIXTURE])
def test_a_member_declared_in_a_test_file_is_not_judged(path: str) -> None:
    outcome = run({RECORDS: member("Fake.unused", "class", (), path=path)})
    assert outcome.status == 0


def test_a_member_declared_twice_is_reported_once_at_its_first_line() -> None:
    records = "\n".join((
        member("Runner.run", "class", (), 3),
        member("Runner.run", "class", (), 4),
    ))
    assert run({RECORDS: records}).lines == FrozenList((
        finding("Runner.run", "public class member", "no code uses it", 3),
        "Found 1 issues",
    ))


def test_other_records_are_not_members() -> None:
    other = json.dumps({
        "decisions": 1,
        "function": "f",
        "layer": "core",
        "line": 1,
        "path": SOURCE,
        "root": "packages/core",
    })
    assert run({RECORDS: other}).status == 0


def test_an_exception_covers_one_member_and_goes_stale_alone() -> None:
    exceptions = "".join((
        entry(SOURCE, "unused-members:Runner.stop"),
        entry(SOURCE, "unused-members:Runner.run"),
        entry(SOURCE, "api"),
    ))
    records = "\n".join((
        member("Runner.run", "class", (OTHER,), 1),
        member("Runner.stop", "class", (), 3),
    ))
    outcome = run({RECORDS: records, "exceptions.toml": exceptions})
    assert outcome.lines == FrozenList((
        (
            f"exceptions.toml ({SOURCE}, unused-members:Runner.run): matches"
            " no finding; fix: remove the entry"
        ),
        "Found 1 issues",
    ))
