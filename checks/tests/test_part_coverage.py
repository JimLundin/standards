from typing import Final

from standards_runtime.collections import FrozenList
from standards_testkit.helpers import entry, load

from checks.base.exceptions import EXCEPTIONS
from checks.base.values import Finding, Outcome
from checks.rules.repository.part_coverage import Gated, checked, gates

ADVICE: Final = (
    "is python source that no `[[part]]` in checks.toml gates; fix: declare a"
    " part of that language whose `path` holds it, or move it into one"
)
STALE: Final = "matches no finding; fix: remove the entry"
ISSUE: Final = "Found 1 issues"


def test_the_root_part_gates_its_language_everywhere() -> None:
    root = Gated(language="python", path=".")
    assert gates(root, path="tools/run.py")
    assert not gates(root, path="crates/web/index.ts")
    assert not gates(Gated(language="python", path="app"), path="tools/run.py")


def test_an_ungated_source_is_a_parts_finding_at_its_path() -> None:
    found = checked(
        ("tools/run.py", "app/a.py", "README.md"),
        parts=(Gated(language="python", path="app"),),
        exceptions=load(None),
    )
    assert found == Outcome(
        lines=FrozenList((f"tools/run.py: {ADVICE}", "Found 1 issues")),
        status=1,
        findings=FrozenList((
            Finding(rule="parts", message=ADVICE, path="tools/run.py"),
        )),
    )


def test_an_excepted_source_is_no_finding_and_an_unmatched_entry_is_stale() -> (
    None
):
    excepted = load(
        entry("tools/run.py", rule="parts") + entry("app/a.py", rule="parts")
    )
    found = checked(
        ("tools/run.py", "app/a.py"),
        parts=(Gated(language="python", path="app"),),
        exceptions=excepted,
    )
    assert found == Outcome(
        lines=FrozenList((
            f"exceptions.toml (app/a.py, parts): {STALE}",
            ISSUE,
        )),
        status=1,
        findings=FrozenList((
            Finding(
                rule="stale-exception",
                message=f"(app/a.py, parts) {STALE}",
                path=EXCEPTIONS,
            ),
        )),
    )
