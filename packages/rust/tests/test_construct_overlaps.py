from typing import Final
lazy from pathlib import Path

from checks.runtime.git import git as run_git
from ordered.types import FrozenList, FrozenOrderedDict
from standards_testkit.helpers import gated

CONSTRUCTS: Final = FrozenOrderedDict({
    "construct-expr-if-let": (
        "pub const fn chained(first: Option<u8>, second: Option<u8>) -> u8 {"
        " if let Some(a) = first && let Some(b) = second"
        " { a.saturating_add(b) } else { 0 } }"
    ),
    "construct-expr-while-let": (
        "pub fn drained(mut jobs: Jobs, open: Gate) {"
        " while let Some(job) = jobs.next() && open.is_open() { job.run(); } }"
    ),
    "construct-generics-where": (
        "pub fn shown<T>(value: T) -> Label where T: Display"
        " { Label::from(value.to_string()) }"
    ),
    "construct-item-trait": (
        "pub trait Area { fn area(&self) -> u64; const SIDES: u8; type Unit; }"
    ),
    "construct-item-foreign-mod": (
        'extern "C" { fn abs(input: i32) -> i32; static errno: i32;'
        " type Handle; }"
    ),
    "construct-pat-ident-ref": (
        "pub fn tail(bytes: &[u8]) -> Tail"
        " { match bytes { [ref remaining @ ..] => Tail::from(remaining) } }"
    ),
    "lifetime": (
        "pub fn shows(f: &mut fmt::Formatter<'_>) -> fmt::Result"
        ' { f.write_str("guard") }'
    ),
})


def git(directory: Path, *arguments: str) -> None:
    done = run_git({}, str(directory), *arguments)
    assert done.returncode == 0, done.stderr


def test_each_overlapping_construct_has_one_finding(tmp_path: Path) -> None:
    project = tmp_path / "project"
    (project / "src").mkdir(parents=True)
    _ = (project / "src/lib.rs").write_text(
        "".join(f"{line}\n" for line in CONSTRUCTS.values()), newline="\n"
    )
    git(project, "init", "-q")
    git(project, "add", "-A")
    git(
        project,
        "-c",
        "user.name=case",
        "-c",
        "user.email=case@example.com",
        "commit",
        "-q",
        "-m",
        "constructs",
    )
    found = FrozenList(
        (finding.line, finding.rule)
        for result in gated("rust", project, "rules").units
        for finding in result.findings
    )
    assert FrozenList(sorted(found)) == FrozenList(enumerate(CONSTRUCTS, 1))
