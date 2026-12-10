from json import dumps
from typing import Final

import pytest
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.results import Err, Ok, Result
from standards_testkit.fixes import (
    assert_each_names_the_fix,
    assert_names_the_fix,
)
from standards_testkit.helpers import entry, load, ok

from checks.base.catalog import Rule, catalog, validate
from checks.base.exceptions import (
    ExceptionDocument,
    ExceptionEntry,
    Exceptions,
    Issue,
    PythonExceptionKey,
    RuleDefinition,
    RuleKey,
    RuleMatcher,
    StructureKey,
    defines_rule,
    python_finding_key,
    read_python_key,
)
from checks.base.exceptions import parse_entry as parse_fields
from checks.base.items import UNNAMED
from checks.base.schema import Malformed, TomlValue
from checks.runtime.decoder import decode_json

CATALOGS: Final = FrozenOrderedDict({"go": catalog("go", entries=())})

NEEDS: Final = (
    "needs a path, a rule and a reason; fix: give it a non-empty `path`,"
    " `rule` and `reason`"
)


def exceptions_for(excepted: str) -> Exceptions:
    return load(entry("src/**", rule=excepted))


@pytest.mark.parametrize(
    ("excepted", "rule", "path"),
    FrozenList((
        ("E501", "E501", "src/a/b.py"),
        ("PUR001", "PUR001:attrs.x", "src/a.py"),
        ("PUR003", "PUR003", "src/a.py"),
        ("PUR001:attrs", "PUR001:attrs", "src/a.py"),
        ("PUR001:attrs", "PUR001:attrs.x", "src/a.py"),
        ("api", "api", "src/lib.rs"),
        ("shell", "shell", "src/main.rs"),
        ("STR002", "STR002:Class.method", "src/a.py"),
        ("STR002:Class.method", "STR002:Class.method", "src/a.py"),
        ("for-range-len", "for-range-len", "src/a.py"),
    )),
)
def test_an_exception_covers_its_rule_in_matching_paths(
    excepted: str, rule: str, path: str
) -> None:
    assert exceptions_for(excepted).covers(rule, path=path, item=UNNAMED)


@pytest.mark.parametrize(
    ("excepted", "rule", "path"),
    FrozenList((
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
    )),
)
def test_an_exception_leaves_other_rules_and_paths(
    excepted: str, rule: str, path: str
) -> None:
    assert not exceptions_for(excepted).covers(rule, path=path, item=UNNAMED)


def parse_entry(index: int, fields: TomlValue) -> Result[ExceptionEntry, Issue]:
    document = ok(
        decode_json(
            dumps(FrozenOrderedDict({"exception": (fields,)}), default=dict),
            schema=ExceptionDocument,
        )
    )
    return parse_fields(
        index, entry=next(iter(document.get("exception", ())), None)
    )


def test_parse_entry_strips_fields() -> None:
    fields: TomlValue = FrozenOrderedDict({
        "path": " src/** ",
        "rule": " E501",
        "reason": "long ",
    })
    assert parse_entry(0, fields) == Ok(
        value=ExceptionEntry(path="src/**", rule="E501", reason="long")
    )


def test_parse_entry_rejects_unknown_keys_in_order() -> None:
    fields: TomlValue = FrozenOrderedDict({
        "path": "a",
        "rule": "b",
        "reason": "c",
        "zeta": 1,
        "alpha": 2,
    })
    issue = Issue(
        path="exceptions.toml",
        message=(
            "exception 3 has unknown keys: alpha, zeta; fix: remove them,"
            " leaving only path, rule, reason and names"
        ),
    )
    assert parse_entry(2, fields) == Err(error=issue)
    assert_names_the_fix(issue.message)


def test_an_unused_exception_keeps_the_names_it_covers() -> None:
    fields: TomlValue = FrozenOrderedDict({
        "path": "a.py",
        "rule": "unused",
        "reason": "r",
        "names": FrozenList((" Mapping.keys", "Mapping.values")),
    })
    assert parse_entry(0, fields) == Ok(
        value=ExceptionEntry(
            path="a.py",
            rule="unused",
            reason="r",
            names=FrozenList(("Mapping.keys", "Mapping.values")),
        )
    )


@pytest.mark.parametrize(
    "names",
    FrozenList((
        FrozenList(),
        FrozenList(("Mapping.keys", " ")),
        FrozenList(("Mapping.keys", 1)),
        "Mapping.keys",
    )),
)
def test_names_must_be_a_list_of_item_names(names: TomlValue) -> None:
    fields: TomlValue = FrozenOrderedDict({
        "path": "a.py",
        "rule": "unused",
        "reason": "r",
        "names": names,
    })
    issue = Issue(
        path="exceptions.toml",
        message=(
            "exception 2 needs `names` as a list of item names such as"
            " `Class.method`; fix: give each name as a non-empty string,"
            " or remove `names`"
        ),
    )
    assert parse_entry(1, fields) == Err(error=issue)
    assert_names_the_fix(issue.message)


def test_any_rule_s_exception_keeps_the_names_it_covers() -> None:
    fields: TomlValue = FrozenOrderedDict({
        "path": "a.py",
        "rule": "E501",
        "reason": "r",
        "names": FrozenList(("f",)),
    })
    assert parse_entry(0, fields) == Ok(
        value=ExceptionEntry(
            path="a.py", rule="E501", reason="r", names=FrozenList(("f",))
        )
    )


@pytest.mark.parametrize(
    "fields",
    FrozenList((
        FrozenOrderedDict({"path": "a", "rule": "b"}),
        FrozenOrderedDict({"path": "a", "rule": "b", "reason": " "}),
        FrozenOrderedDict({"path": "a", "rule": 1, "reason": "c"}),
        "not a table",
    )),
)
def test_parse_entry_needs_all_fields(fields: TomlValue) -> None:
    issue = Issue(path="exceptions.toml", message=f"exception 1 {NEEDS}")
    assert parse_entry(0, fields) == Err(error=issue)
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
        entry("a/**", rule="E501", reason="x")
        + "[[exception]]\npath = 'b'\n"
        + entry("c", rule="F401", reason="y")
        + "[other]\n[more]\n"
    )
    exceptions = load(text)
    assert exceptions.entries == (
        ExceptionEntry(path="a/**", rule="E501", reason="x"),
        ExceptionEntry(path="c", rule="F401", reason="y"),
    )
    assert isinstance(exceptions.entries, FrozenList)
    assert exceptions.problems == (
        Issue(path="exceptions.toml", message=f"exception 2 {NEEDS}"),
        Issue(
            path="exceptions.toml",
            message="unknown table `other`; fix: remove it",
        ),
        Issue(
            path="exceptions.toml",
            message="unknown table `more`; fix: remove it",
        ),
    )
    assert_each_names_the_fix(exceptions.problems)


def test_a_rule_excepted_twice_is_shaped_wrong() -> None:
    once = entry("a.py", rule="unused", reason="x") + "names = ['f', 'g']\n"
    assert load(once + entry("b.py", rule="E501", reason="y")).problems == ()
    (problem,) = load(once + entry("b.py", rule="unused", reason="z")).problems
    assert problem == Issue(
        path="exceptions.toml",
        message=(
            "rule `unused` has 2 exceptions, so the rule is shaped wrong; fix:"
            " reshape the rule or the code until it needs at most one"
        ),
    )


@pytest.mark.parametrize(
    ("language", "rule", "expected"),
    FrozenList((("go", "lint/eslint/no-bitwise", ""),)),
)
def test_kind(language: str, rule: str, expected: str) -> None:
    found = CATALOGS.get(language)
    assert found is not None
    assert found.kind(rule) == expected


@pytest.mark.parametrize(
    ("text", "key"),
    FrozenList((
        ("STR001", StructureKey(code="STR001")),
        ("STR001:A.method", StructureKey(code="STR001", qualifier="A.method")),
        ("STR002", StructureKey(code="STR002")),
        ("STR002:A.method", StructureKey(code="STR002", qualifier="A.method")),
        ("for-range-len", RuleKey(rule_id="for-range-len")),
    )),
)
def test_python_exception_keys_round_trip(
    text: str, key: PythonExceptionKey
) -> None:
    assert read_python_key(text) == key
    assert key.written() == text


def test_typed_findings_match_only_the_named_function_or_the_file() -> None:
    loaded = load(
        entry("src/qualified.py", rule="STR001:C.method")
        + entry("src/file_wide.py", rule="STR002")
        + entry("src/matcher.py", rule="for-range-len")
    )
    assert loaded.covers(
        StructureKey(code="STR001", qualifier="C.method"),
        path="src/qualified.py",
        item=UNNAMED,
    )
    assert not loaded.covers(
        StructureKey(code="STR001", qualifier="C.method.inner"),
        path="src/qualified.py",
        item=UNNAMED,
    )
    assert not loaded.covers(
        StructureKey(code="STR002", qualifier="C.method"),
        path="src/qualified.py",
        item=UNNAMED,
    )
    assert loaded.covers(
        StructureKey(code="STR002", qualifier="f"),
        path="src/file_wide.py",
        item=UNNAMED,
    )
    assert loaded.covers(
        StructureKey(code="STR002", qualifier="f.inner"),
        path="src/file_wide.py",
        item=UNNAMED,
    )
    assert not loaded.covers(
        StructureKey(code="STR002", qualifier="f"),
        path="src/other.py",
        item=UNNAMED,
    )
    assert loaded.covers(
        RuleKey(rule_id="for-range-len"), path="src/matcher.py", item=UNNAMED
    )
    assert not loaded.covers(
        RuleKey(rule_id="other-rule"), path="src/matcher.py", item=UNNAMED
    )


def test_unparseable_structure_finding_does_not_match_file_wide_rule() -> None:
    assert not exceptions_for("STR001").covers(
        "STR001:", path="src/a.py", item=UNNAMED
    )


def test_every_malformed_entry_is_a_problem() -> None:
    loaded = load(
        entry("", rule="E501")
        + entry("a.py", rule="")
        + entry("a.py", rule="E1")
    )
    assert len(loaded.problems) == 2
    assert len(loaded.entries) == 1


def test_a_structure_finding_is_keyed_by_its_scope() -> None:
    assert python_finding_key("STR001", scope="C.f") == StructureKey(
        code="STR001", qualifier="C.f"
    )
    assert python_finding_key("rules", scope="rule") == RuleKey(rule_id="rule")
    assert python_finding_key("E501", scope="") == "E501"
    assert python_finding_key("PUR001", scope="f") == "PUR001:f"


def test_an_entry_naming_a_rule_no_exception_covers_is_refused() -> None:
    rules = catalog(
        "rust",
        entries=(
            Rule(
                kind="api",
                statement="A public API takes only data.",
                exceptable=False,
            ),
        ),
    )
    exceptions = load(
        entry("src/a.rs", rule="api") + entry("src/a.rs", rule="mode")
    )
    issues = validate(
        rules, exceptions=exceptions, files=("src/a.rs",), attributes=()
    )
    assert issues == (
        Issue(
            path="exceptions.toml (src/a.rs, api)",
            message=(
                "names a rule no exception can cover; fix: change the code to"
                " pass the rule, and remove the entry"
            ),
        ),
    )


UNUSED_RULES: Final = catalog(
    "fake", entries=(Rule(kind="unused", statement="Every item is used."),)
)


def test_names_over_a_typescript_file_are_refused_with_the_fix() -> None:
    exceptions = load(entry("src/*", rule="unused") + 'names = ["f"]\n')
    issues = validate(
        UNUSED_RULES,
        exceptions=exceptions,
        files=("src/a.py", "src/b.ts"),
        attributes=(),
    )
    assert issues == (
        Issue(
            path="exceptions.toml (src/*, unused)",
            message=(
                "names items, which `unused` reads only in Python files and"
                " one package.json, and its path covers `src/b.ts`; fix:"
                " narrow the path to Python files or one package.json, or"
                " remove `names`"
            ),
        ),
    )


def test_an_entry_without_names_may_cover_several_manifests() -> None:
    exceptions = load(entry("*/package.json", rule="unused"))
    files = ("a/package.json", "b/package.json")
    assert not validate(
        UNUSED_RULES, exceptions=exceptions, files=files, attributes=()
    )


def test_names_over_several_manifests_are_refused_with_the_fix() -> None:
    exceptions = load(
        entry("*/package.json", rule="unused") + 'names = ["a"]\n'
    )
    files = ("a/package.json", "b/package.json")
    assert validate(
        UNUSED_RULES, exceptions=exceptions, files=files, attributes=()
    ) == (
        Issue(
            path="exceptions.toml (*/package.json, unused)",
            message=(
                "names a package.json's binaries and dependencies, which knip"
                " ignores in one workspace, and its path covers"
                " `a/package.json`, `b/package.json`; fix: point the path at"
                " one package.json"
            ),
        ),
    )


def test_exact_names_over_one_manifest_are_valid() -> None:
    exceptions = load(entry("package.json", rule="unused") + 'names = ["a"]\n')
    assert not validate(
        UNUSED_RULES,
        exceptions=exceptions,
        files=("package.json",),
        attributes=(),
    )


def test_a_pattern_name_over_one_manifest_is_refused_with_the_fix() -> None:
    exceptions = load(
        entry("package.json", rule="unused") + 'names = ["@a/*"]\n'
    )
    assert validate(
        UNUSED_RULES,
        exceptions=exceptions,
        files=("package.json",),
        attributes=(),
    ) == (
        Issue(
            path="exceptions.toml (package.json, unused)",
            message=(
                "names `@a/*`, which knip reads as a pattern; fix: name the"
                " binary or dependency exactly"
            ),
        ),
    )


def test_a_rule_definition_defines_only_the_rule_it_names() -> None:
    assert defines_rule(
        Ok(value=RuleDefinition(id="tidy", rule=RuleMatcher())),
        key=RuleKey(rule_id="tidy"),
    )
    assert not defines_rule(
        Ok(value=RuleDefinition(id="other", rule=RuleMatcher())),
        key=RuleKey(rule_id="tidy"),
    )
    assert not defines_rule(
        Err(error=Malformed(message="bad")), key=RuleKey(rule_id="tidy")
    )


def test_names_over_one_python_file_are_valid() -> None:
    exceptions = load(entry("src/a.py", rule="unused") + 'names = ["f"]\n')
    assert not validate(
        UNUSED_RULES, exceptions=exceptions, files=("src/a.py",), attributes=()
    )


def test_paths_lists_the_paths_of_the_entries_for_a_rule() -> None:
    exceptions = load(
        entry("a_*", rule="flaky")
        + entry("src/b.rs", rule="api")
        + entry("c", rule="flaky")
    )
    assert exceptions.paths("flaky") == ("a_*", "c")
    assert exceptions.paths("mode") == ()
