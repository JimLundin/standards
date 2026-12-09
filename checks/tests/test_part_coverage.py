import hashlib
from typing import Final

from ordered.types import FrozenList
from standards_testkit.helpers import entry, load

from checks.base.exceptions import EXCEPTIONS
from checks.base.values import Finding, Outcome
from checks.rules.repository.part_coverage import (
    Gated,
    checked,
    coverage_version,
    gates,
)

ADVICE: Final = (
    "is python source that no `[[part]]` in checks.toml gates; fix: declare a"
    " part of that language whose `path` holds it, or move it into one"
)
STALE: Final = "matches no finding; fix: remove the entry"
ISSUE: Final = "Found 1 issues"


def test_coverage_version_hashes_each_path_ended_by_nul() -> None:
    assert coverage_version(("a.py", "b\udcff.py")) == (
        hashlib.sha256(b"a.py\0b\xff.py\0").hexdigest()
    )


def test_the_root_part_gates_its_language_everywhere() -> None:
    root = Gated("python", ".")
    assert gates(root, "tools/run.py")
    assert not gates(root, "crates/web/index.ts")
    assert not gates(Gated("python", "app"), "tools/run.py")


def test_an_ungated_source_is_a_parts_finding_at_its_path() -> None:
    found = checked(
        ("tools/run.py", "app/a.py", "README.md"),
        (Gated("python", "app"),),
        load(None),
    )
    assert found == Outcome(
        FrozenList((f"tools/run.py: {ADVICE}", "Found 1 issues")),
        1,
        findings=FrozenList((Finding("parts", ADVICE, "tools/run.py"),)),
    )


def test_an_excepted_source_is_no_finding_and_an_unmatched_entry_is_stale() -> (
    None
):
    excepted = load(entry("tools/run.py", "parts") + entry("app/a.py", "parts"))
    found = checked(
        ("tools/run.py", "app/a.py"), (Gated("python", "app"),), excepted
    )
    assert found == Outcome(
        FrozenList((f"exceptions.toml (app/a.py, parts): {STALE}", ISSUE)),
        1,
        findings=FrozenList((
            Finding(
                "stale-exception", f"(app/a.py, parts) {STALE}", EXCEPTIONS
            ),
        )),
    )
