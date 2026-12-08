import pytest
from checks.base.values import required
from checks.rules.repository.policy import (
    INLINE_TESTS,
    WRAPPED_TESTS,
    Policy,
    paths,
)
from ordered.types import FrozenList, FrozenOrderedDict
from standards_testkit.fixes import assert_names_the_fix
from standards_testkit.helpers import entry, lines, load

from standards_rust.rules.drift import RUST
from tests.texts import policy_run as run

STD = "C:/standards"
CONFIGURATIONS = FrozenOrderedDict({"rust": RUST})
NEEDS = (
    "needs a path, a rule and a reason; fix: give it a non-empty `path`,"
    " `rule` and `reason`"
)
UNTRACKED = (
    "path matches no tracked file; fix: point the path at a tracked file,"
    " or remove the entry"
)
STALE = "matches no drift; fix: remove the entry"
UNKNOWN = "unknown rule for rust; fix: name a rule the rust checks print, or remove the entry"


def test_policy_validates_rust_exceptions() -> None:
    texts = {
        "exceptions.toml": entry("src/lib.rs", "Bad-Rule")
        + entry("src/lib.rs", "Worse-Rule")
        + entry("src/lib.rs", "clippy::a")
        + entry("gone/**", "dead_code")
        + entry("profiles/**", "drift:lints.rust.x")
        + entry("src/lib.rs", "clippy::b"),
        "Cargo.toml": "",
        "src/lib.rs": '#[expect(clippy::a, reason = "x")]\nfn f() {}\n',
    }
    outcome = run(
        Policy(RUST, STD, FrozenList(("Cargo.toml", "src/lib.rs"))), texts
    )
    assert lines(outcome) == (
        f"exceptions.toml (src/lib.rs, Bad-Rule): {UNKNOWN}",
        f"exceptions.toml (src/lib.rs, Worse-Rule): {UNKNOWN}",
        f"exceptions.toml (gone/**, dead_code): {UNTRACKED}",
        (
            "exceptions.toml (src/lib.rs, clippy::b): no matching #[expect]"
            " attribute; fix: remove the entry"
        ),
        f"exceptions.toml (profiles/**, drift:lints.rust.x): {STALE}",
        "Found 5 issues",
    )


def test_policy_refuses_an_inline_rust_test_module_and_passes_tests_rs() -> (
    None
):
    source = (
        'const S: &str = "#[cfg(test)] mod t { }";\n'
        "#[cfg(test)]\n"
        "impl S {}\n"
        "#[cfg(test)]\n"
        '#[expect(clippy::a, reason = "x")]\n'
    )
    inline = f"{source}mod tests {{\n    #[test]\n    fn t() {{}}\n}}\n"
    moved = f"{source}mod tests;\n"
    tests = "#[test]\nfn t() {}\n"
    files = ("src/lib.rs", "src/tests.rs")
    texts = {"exceptions.toml": entry("src/lib.rs", "clippy::a")}
    refused = run(
        Policy(RUST, STD, FrozenList(files)),
        {**texts, "src/lib.rs": inline, "src/tests.rs": tests},
    )
    passed = run(
        Policy(RUST, STD, FrozenList(files)),
        {**texts, "src/lib.rs": moved, "src/tests.rs": tests},
    )
    assert lines(refused) == (f"src/lib.rs:6: {INLINE_TESTS}", "Found 1 issues")
    assert lines(passed) == ("All checks passed",)


def test_a_test_only_module_under_tests_is_told_to_drop_its_cfg() -> None:
    text = "#[cfg(test)]\nmod vectors {}\n"
    outcome = run(
        Policy(RUST, STD, FrozenList(("tests/a.rs",))), {"tests/a.rs": text}
    )
    assert_names_the_fix(WRAPPED_TESTS)
    assert "#![cfg(test)]" in WRAPPED_TESTS
    assert "drop" in WRAPPED_TESTS
    assert lines(outcome) == (
        f"tests/a.rs:2: {WRAPPED_TESTS}",
        "Found 1 issues",
    )
    file_level = "#![cfg(test)]\n\n#[test]\nfn vectors() {}\n"
    passed = run(
        Policy(RUST, STD, FrozenList(("tests/a.rs",))),
        {"tests/a.rs": file_level},
    )
    assert lines(passed) == ("All checks passed",)


def test_flaky_tests_are_named_not_tracked_paths() -> None:
    texts = {
        "exceptions.toml": entry("refresh_*", "flaky")
        + entry("x", "flaky", " "),
        "Cargo.toml": "",
    }
    outcome = run(Policy(RUST, STD, FrozenList(("Cargo.toml",))), texts)
    assert lines(outcome) == (
        f"exceptions.toml: exception 2 {NEEDS}",
        "Found 1 issues",
    )


def test_paths_name_slop_definitions_for_python_alone() -> None:
    excepted = load(entry("src/a.rs", "slop:for-range-len"))
    policy = Policy(RUST, STD, FrozenList(("src/a.rs",)))
    assert not any("slop" in path for path in paths(policy, excepted))


@pytest.mark.parametrize(
    ("language", "file", "probe"),
    [("rust", "tests/a.rs", 'fn probe() {{ eprintln!("{tag}"); }}')],
)
def test_policy_reports_leftover_debug_probes(
    language: str, file: str, probe: str
) -> None:
    probe_id = "a1F2"
    tag = f"[DEBUG-{probe_id}]"
    text = "\n".join(probe.format(tag=value) for value in ("[DEBUG-123]", tag))
    outcome = run(
        Policy(
            required(CONFIGURATIONS, language),
            STD,
            FrozenList((file, "README.md")),
        ),
        {file: text, "README.md": tag},
    )
    assert lines(outcome) == (
        f"{file}:2: leftover debug tag {tag}; fix: remove the temporary instrumentation",
        "Found 1 issues",
    )
    assert outcome.status == 1


@pytest.mark.parametrize(
    ("language", "path", "source"), [("rust", "a.rs", "fn f() {}")]
)
@pytest.mark.parametrize("rule", ["comment", "record-format"])
def test_clean_source_reports_its_stale_policy_exception(
    language: str, path: str, source: str, rule: str
) -> None:
    outcome = run(
        Policy(required(CONFIGURATIONS, language), STD, FrozenList((path,))),
        {"exceptions.toml": entry(path, rule), path: source},
    )
    assert outcome.lines == (
        f"exceptions.toml ({path}, {rule}): matches no finding; fix: remove the entry",
        "Found 1 issues",
    )
