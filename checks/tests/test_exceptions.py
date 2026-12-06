import pytest
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet
from standards_python.rules.catalog import PYTHON_RULES
from standards_rust.rules.catalog import RUST_RULES
from standards_testkit.fixes import (
    assert_each_names_the_fix,
    assert_names_the_fix,
)
from standards_testkit.helpers import entry, load
from standards_typescript.rules.catalog import TYPESCRIPT_RULES

from checks.base.catalog import Rule, catalog, validate
from checks.base.exceptions import (
    ExceptionDocument,
    ExceptionEntry,
    Exceptions,
    Issue,
    PythonExceptionKey,
    SlopKey,
    StructureKey,
    python_finding_key,
    read_python_key,
)
from checks.base.exceptions import parse_entry as parse_fields
from checks.base.schema import TomlValue, valid
from checks.base.values import required
from checks.runtime.decoder import validate as validate_payload

CATALOGS = FrozenOrderedDict({
    "python": PYTHON_RULES,
    "rust": RUST_RULES,
    "typescript": TYPESCRIPT_RULES,
    "go": catalog("go", ()),
})

NEEDS = (
    "needs a path, a rule and a reason; fix: give it a non-empty `path`,"
    " `rule` and `reason`"
)


def exceptions_for(excepted: str) -> Exceptions:
    return load(entry("src/**", excepted))


@pytest.mark.parametrize(
    ("excepted", "rule", "path"),
    [
        ("E501", "E501", "src/a/b.py"),
        ("PUR001", "PUR001:attrs.x", "src/a.py"),
        ("PUR003", "PUR003", "src/a.py"),
        ("PUR001:attrs", "PUR001:attrs", "src/a.py"),
        ("PUR001:attrs", "PUR001:attrs.x", "src/a.py"),
        ("api", "api", "src/lib.rs"),
        ("shell", "shell", "src/main.rs"),
        ("STR002", "STR002:Class.method", "src/a.py"),
        ("STR002:Class.method", "STR002:Class.method", "src/a.py"),
        ("slop:for-range-len", "slop:for-range-len", "src/a.py"),
    ],
)
def test_an_exception_covers_its_rule_in_matching_paths(
    excepted: str, rule: str, path: str
) -> None:
    assert exceptions_for(excepted).covers(rule, path)


@pytest.mark.parametrize(
    ("excepted", "rule", "path"),
    [
        ("E501", "E502", "src/a/b.py"),
        ("E501", "E501", "tests/a.py"),
        ("drift:tool", "drift:tool.ruff", "src/a.py"),
        ("PUR001", "PUR002:attrs", "src/a.py"),
        ("PUR001:attrs", "PUR001:attrsx", "src/a.py"),
        ("PUR001:attrs", "PUR001", "src/a.py"),
        ("PUR001:attrs", "PUR001:attrs", "tests/a.py"),
        ("shell", "api", "src/lib.rs"),
        ("api", "shell", "src/lib.rs"),
        ("STR002:f", "STR002:g", "src/a.py"),
        ("STR002:f", "STR002:f.inner", "src/a.py"),
        ("STR002:f", "STR001:f", "src/a.py"),
        ("STR002:f", "STR002", "src/a.py"),
    ],
)
def test_an_exception_leaves_other_rules_and_paths(
    excepted: str, rule: str, path: str
) -> None:
    assert not exceptions_for(excepted).covers(rule, path)


def parse_entry(index: int, fields: TomlValue) -> ExceptionEntry | Issue:
    document = valid(
        validate_payload({"exception": [fields]}, ExceptionDocument)
    )
    return parse_fields(index, next(iter(document.get("exception", ())), None))


def test_parse_entry_strips_fields() -> None:
    fields: TomlValue = {"path": " src/** ", "rule": " E501", "reason": "long "}
    assert parse_entry(0, fields) == ExceptionEntry("src/**", "E501", "long")


def test_parse_entry_rejects_unknown_keys_in_order() -> None:
    fields: TomlValue = {
        "path": "a",
        "rule": "b",
        "reason": "c",
        "zeta": 1,
        "alpha": 2,
    }
    issue = parse_entry(2, fields)
    assert isinstance(issue, Issue)
    assert issue == Issue(
        "exceptions.toml",
        (
            "exception 3 has unknown keys: alpha, zeta; fix: remove them,"
            " leaving only path, rule, reason and names"
        ),
    )
    assert_names_the_fix(issue.message)


def test_an_unused_exception_keeps_the_names_it_covers() -> None:
    fields: TomlValue = {
        "path": "a.py",
        "rule": "unused",
        "reason": "r",
        "names": [" Mapping.keys", "Mapping.values"],
    }
    assert parse_entry(0, fields) == ExceptionEntry(
        "a.py", "unused", "r", FrozenList(("Mapping.keys", "Mapping.values"))
    )


@pytest.mark.parametrize(
    "names", [[], ["Mapping.keys", " "], ["Mapping.keys", 1], "Mapping.keys"]
)
def test_names_must_be_a_list_of_item_names(names: TomlValue) -> None:
    fields: TomlValue = {
        "path": "a.py",
        "rule": "unused",
        "reason": "r",
        "names": names,
    }
    issue = parse_entry(1, fields)
    assert issue == Issue(
        "exceptions.toml",
        (
            "exception 2 needs `names` as a list of item names such as"
            " `Class.method`; fix: give each name as a non-empty string,"
            " or remove `names`"
        ),
    )
    assert isinstance(issue, Issue)
    assert_names_the_fix(issue.message)


def test_only_an_unused_exception_takes_names() -> None:
    fields: TomlValue = {
        "path": "a.py",
        "rule": "E501",
        "reason": "r",
        "names": ["f"],
    }
    issue = parse_entry(0, fields)
    assert issue == Issue(
        "exceptions.toml",
        (
            "exception 1 names items, which only rule `unused` takes; fix:"
            " remove `names`"
        ),
    )
    assert isinstance(issue, Issue)
    assert_names_the_fix(issue.message)


@pytest.mark.parametrize(
    "fields",
    [
        {"path": "a", "rule": "b"},
        {"path": "a", "rule": "b", "reason": " "},
        {"path": "a", "rule": 1, "reason": "c"},
        "not a table",
    ],
)
def test_parse_entry_needs_all_fields(fields: TomlValue) -> None:
    issue = parse_entry(0, fields)
    assert isinstance(issue, Issue)
    assert issue == Issue("exceptions.toml", f"exception 1 {NEEDS}")
    assert_names_the_fix(issue.message)


def test_load_without_a_file() -> None:
    exceptions = load(None)
    assert exceptions.entries == ()
    assert exceptions.problems == ()


def test_load_reports_invalid_toml() -> None:
    exceptions = load("[[exception]\n")
    assert exceptions.entries == ()
    (problem,) = exceptions.problems
    assert problem.path == "exceptions.toml"
    assert problem.message.startswith("invalid TOML: ")
    assert problem.message.endswith(
        "; fix: correct the TOML where the error points"
    )
    assert_names_the_fix(problem.message)


def test_load_keeps_entries_and_reports_problems_in_order() -> None:
    text = (
        entry("a/**", "E501", "x")
        + "[[exception]]\npath = 'b'\n"
        + entry("c", "F401", "y")
        + "[other]\n[more]\n"
    )
    exceptions = load(text)
    assert exceptions.entries == (
        ExceptionEntry("a/**", "E501", "x"),
        ExceptionEntry("c", "F401", "y"),
    )
    assert isinstance(exceptions.entries, FrozenList)
    assert exceptions.problems == (
        Issue("exceptions.toml", f"exception 2 {NEEDS}"),
        Issue("exceptions.toml", "unknown table `other`; fix: remove it"),
        Issue("exceptions.toml", "unknown table `more`; fix: remove it"),
    )
    assert_each_names_the_fix(exceptions.problems)


def test_validate_names_the_fix_for_each_entry_that_applies_to_nothing() -> (
    None
):
    exceptions = load(
        entry("src/lib.rs", "Bad-Rule")
        + entry("gone/**", "dead_code")
        + entry("src/lib.rs", "clippy::b")
        + entry("src/lib.rs", "clippy::a")
    )
    issues = validate(
        RUST_RULES,
        exceptions,
        ("src/lib.rs",),
        FrozenOrderedSet((("src/lib.rs", "clippy::a"),)),
    )
    assert issues == (
        Issue(
            "exceptions.toml (src/lib.rs, Bad-Rule)",
            (
                "unknown rule for rust; fix: name a rule the rust checks print,"
                " or remove the entry"
            ),
        ),
        Issue(
            "exceptions.toml (gone/**, dead_code)",
            (
                "path matches no tracked file; fix: point the path at a tracked"
                " file, or remove the entry"
            ),
        ),
        Issue(
            "exceptions.toml (src/lib.rs, clippy::b)",
            "no matching #[expect] attribute; fix: remove the entry",
        ),
    )
    assert_each_names_the_fix(issues)


@pytest.mark.parametrize(
    ("language", "rule", "expected"),
    [
        ("python", "mutation", "mutation"),
        ("rust", "mutation", "mutation"),
        ("typescript", "mutation", "mutation"),
        ("rust", "std", "attribute"),
        ("rust", "api", "api"),
        ("rust", "shell", "shell"),
        ("rust", "flaky", "flaky"),
        ("python", "flaky", "ruff"),
        ("typescript", "flaky", ""),
        ("typescript", "shell", "shell"),
        ("python", "shell", "shell"),
        ("python", "std", "ruff"),
        ("typescript", "api", "api"),
        ("python", "drift:tool.ruff", "drift"),
        ("rust", "drift:x", "drift"),
        ("python", "IMM002", "immutability"),
        ("python", "IMM02", "ruff"),
        ("python", "PUR001", "purity"),
        ("python", "PUR001:attrs.x", "purity"),
        ("python", "PUR001:", "ruff"),
        ("python", "unused", "unused"),
        ("typescript", "unused", "unused"),
        ("python", "slop:for-range-len", "slop"),
        ("python", "STR001", "structure"),
        ("python", "STR002", "structure"),
        ("python", "STR002:Class.method", "structure"),
        ("python", "STR002:", ""),
        ("python", "STR01", ""),
        ("python", "slop:", ""),
        ("python", "slop:bogus.rule", ""),
        ("python", "slop", ""),
        ("python", "STR002:C..method", ""),
        ("python", "simplify-boolean-expression", "ruff"),
        ("rust", "slop:for-range-len", ""),
        ("python", "E501", "ruff"),
        ("rust", "clippy::shadow_reuse", "attribute"),
        ("rust", "dead_code", "attribute"),
        ("rust", "Dead-Code", ""),
        ("typescript", "lint/typescript/no-floating-promises", "oxlint"),
        ("typescript", "lint/eslint/no-bitwise", "oxlint"),
        ("typescript", "lint/standards/no-module-state", "oxlint"),
        ("typescript", "lint/@nkzw/no-instanceof", "oxlint"),
        ("typescript", "lint/@scope/plugin/a-rule", "oxlint"),
        ("typescript", "lint/@/no-instanceof", ""),
        ("typescript", "lint/no-bitwise", ""),
        ("typescript", "typescript/no-floating-promises", ""),
        ("typescript", "purity:lodash", "purity"),
        ("typescript", "purity:@effect/platform-node/NodeRuntime", "purity"),
        ("typescript", "purity:", ""),
        ("python", "purity:lodash", "ruff"),
        ("go", "lint/eslint/no-bitwise", ""),
        ("rust", "workflows/expression", "workflows"),
        ("typescript", "workflows/shellcheck", "workflows"),
        ("python", "workflows/shellcheck/SC2086", "workflows"),
        ("rust", "workflows/shellcheck/2086", ""),
        ("python", "workflows/Expression", "ruff"),
    ],
)
def test_kind(language: str, rule: str, expected: str) -> None:
    assert required(CATALOGS, language).kind(rule) == expected


def test_python_rules_validate_against_their_definitions() -> None:
    rules = (
        "slop:for-range-len",
        "slop:no-such-rule",
        "STR001",
        "STR002:Class.method",
        "STR009",
    )
    exceptions = load("".join(entry("src/a.py", rule) for rule in rules))
    defined = (SlopKey("for-range-len"),)
    issues = validate(PYTHON_RULES, exceptions, ("src/a.py",), (), defined)
    assert issues == (
        Issue(
            "exceptions.toml (src/a.py, slop:no-such-rule)",
            "unknown rule for python; fix: name a rule the python checks print, or remove the entry",
        ),
        Issue(
            "exceptions.toml (src/a.py, STR009)",
            "unknown rule for python; fix: name a rule the python checks print, or remove the entry",
        ),
    )


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("STR001", StructureKey("STR001")),
        ("STR001:A.method", StructureKey("STR001", "A.method")),
        ("STR002", StructureKey("STR002")),
        ("STR002:A.method", StructureKey("STR002", "A.method")),
        ("slop:for-range-len", SlopKey("for-range-len")),
    ],
)
def test_python_exception_keys_round_trip(
    text: str, key: PythonExceptionKey
) -> None:
    assert read_python_key(text) == key
    assert key.written() == text


def test_typed_findings_match_only_the_named_function_or_the_file() -> None:
    loaded = load(
        entry("src/qualified.py", "STR001:C.method")
        + entry("src/file_wide.py", "STR002")
        + entry("src/matcher.py", "slop:for-range-len")
    )
    assert loaded.covers(StructureKey("STR001", "C.method"), "src/qualified.py")
    assert not loaded.covers(
        StructureKey("STR001", "C.method.inner"), "src/qualified.py"
    )
    assert not loaded.covers(
        StructureKey("STR002", "C.method"), "src/qualified.py"
    )
    assert loaded.covers(StructureKey("STR002", "f"), "src/file_wide.py")
    assert loaded.covers(StructureKey("STR002", "f.inner"), "src/file_wide.py")
    assert not loaded.covers(StructureKey("STR002", "f"), "src/other.py")
    assert loaded.covers(SlopKey("for-range-len"), "src/matcher.py")
    assert not loaded.covers(SlopKey("other-rule"), "src/matcher.py")


def test_unparseable_structure_finding_does_not_match_file_wide_rule() -> None:
    assert not exceptions_for("STR001").covers("STR001:", "src/a.py")


def test_names_over_a_typescript_file_are_refused_with_the_fix() -> None:
    exceptions = load(entry("src/*", "unused") + 'names = ["f"]\n')
    issues = validate(PYTHON_RULES, exceptions, ("src/a.py", "src/b.ts"), ())
    assert issues == (
        Issue(
            "exceptions.toml (src/*, unused)",
            (
                "names items, which only Python's unused checks and knip's"
                " package.json checks read, and its path covers `src/b.ts`;"
                " fix: narrow the path to Python files or one package.json, or"
                " remove `names`"
            ),
        ),
    )


def test_an_entry_without_names_may_cover_several_manifests() -> None:
    exceptions = load(entry("*/package.json", "unused"))
    files = ("a/package.json", "b/package.json")
    assert not validate(PYTHON_RULES, exceptions, files, ())


def test_every_malformed_entry_is_a_problem() -> None:
    loaded = load(entry("", "E501") + entry("a.py", "") + entry("a.py", "E1"))
    assert len(loaded.problems) == 2
    assert len(loaded.entries) == 1


def test_a_structure_finding_is_keyed_by_its_scope() -> None:
    assert python_finding_key("STR001", "C.f") == StructureKey("STR001", "C.f")
    assert python_finding_key("slop", "rule") == SlopKey("rule")
    assert python_finding_key("E501", "") == "E501"
    assert python_finding_key("PUR001", "f") == "PUR001:f"


def test_an_entry_naming_a_rule_no_exception_covers_is_refused() -> None:
    rules = catalog(
        "rust",
        (Rule("api", "A public API takes only data.", exceptable=False),),
    )
    exceptions = load(entry("src/a.rs", "api") + entry("src/a.rs", "mode"))
    issues = validate(rules, exceptions, ("src/a.rs",), ())
    assert issues == (
        Issue(
            "exceptions.toml (src/a.rs, api)",
            (
                "names a rule no exception can cover; fix: change the code to"
                " pass the rule, and remove the entry"
            ),
        ),
    )


def test_a_known_rule_is_exceptable_and_an_unknown_one_is_not() -> None:
    assert TYPESCRIPT_RULES.exceptable("lint/eslint/no-bitwise")
    assert not TYPESCRIPT_RULES.exceptable("no-such-rule")
