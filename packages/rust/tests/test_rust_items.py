from typing import Final
lazy from pathlib import Path

from ordered.types import FrozenList
from standards_testkit.helpers import entry, gated
from standards_testkit.worktrees import tracked_project

LIBRARY: Final = """\
#[derive(Debug, Display)]
pub struct Config;

pub struct Listener;

impl Listener {
    #[cfg(unix)]
    pub fn socket(&self) {}
}
"""
NAMED: Final = (
    entry("src/lib.rs", "construct-derive")
    + 'names = ["Config"]\n'
    + entry("src/lib.rs", "cfg-predicate")
    + 'names = ["Listener.socket"]\n'
)


def test_an_attribute_s_finding_is_named_by_the_item_it_precedes(
    tmp_path: Path,
) -> None:
    project = tracked_project(
        tmp_path / "project", {"src/lib.rs": LIBRARY, "exceptions.toml": NAMED}
    )
    (result,) = gated("rust", project, "rules").units
    assert (
        FrozenList(
            f"{found.path}:{found.line}: {found.rule}"
            for found in result.findings
            if found.rule in {"construct-derive", "cfg-predicate"}
            or found.path == "exceptions.toml"
        )
        == FrozenList()
    )
