from typing import Final
lazy from pathlib import Path

from standards_testkit.gates import unnamed
from standards_testkit.helpers import entry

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
    files = {"src/lib.rs": LIBRARY, "exceptions.toml": NAMED}
    rules = ("construct-derive", "cfg-predicate")
    assert unnamed("rust", tmp_path / "project", files, rules) == ()
