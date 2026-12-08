lazy from collections.abc import Mapping

import pytest
from checks.base.values import Finding, Outcome, required
from checks.rules.repository.policy import Policy, paths
from ordered.types import FrozenList, FrozenOrderedDict
from standards_testkit.helpers import entry, lines, load

from standards_python.gates.python import HOME as PY
from standards_python.gates.python import STANDARD_POLICY
from tests.texts import policy_run as run

STD = "C:/standards"
PYTHON = STANDARD_POLICY.configuration
CONFIGURATIONS = FrozenOrderedDict({"python": PYTHON})
NEEDS = (
    "needs a path, a rule and a reason; fix: give it a non-empty `path`,"
    " `rule` and `reason`"
)
UNTRACKED = (
    "path matches no tracked file; fix: point the path at a tracked file,"
    " or remove the entry"
)
STALE = "matches no drift; fix: remove the entry"


UNKNOWN_PYTHON = "unknown rule for python; fix: name a rule the python checks print, or remove the entry"


def test_paths_list_project_then_standard_files() -> None:
    files = ("src/a.py", "README.md", "tests/conftest.py")
    policy = Policy(PYTHON, STD, FrozenList(files))
    assert paths(policy, load(None)) == (
        FrozenList((
            "exceptions.toml",
            "pyproject.toml",
            "src/a.py",
            "tests/conftest.py",
            f"{PY}/config/pyproject.toml",
            f"{PY}/config/conftest.py",
        ))
    )


def test_policy_passes_a_clean_project() -> None:
    outcome = run(
        Policy(PYTHON, STD, FrozenList(("a.py",))), {"a.py": "x = 1\n"}
    )
    assert outcome == Outcome(FrozenList(("All checks passed",)), 0)


@pytest.mark.parametrize(
    ("language", "file", "probe"), [("python", "a.py", 'print("{tag}")')]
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


def test_policy_reports_problems_exceptions_suppressions_and_drift_in_order() -> (
    None
):
    texts = {
        "exceptions.toml": entry("src/**", "E501")
        + entry("gone/**", "F401")
        + entry("src/a.py", "PUR001:x")
        + entry("pyproject.toml", "drift:tool.pytest.addopts:--b")
        + "[[exception]]\npath = 'x'\n",
        "pyproject.toml": "",
        "src/a.py": "x = 1  # noqa\n",
        f"{PY}/config/pyproject.toml": '[tool.pytest]\naddopts = ["--a", "--b"]\n',
    }
    outcome = run(
        Policy(PYTHON, STD, FrozenList(("src/a.py", "pyproject.toml"))), texts
    )
    assert lines(outcome) == (
        f"exceptions.toml: exception 5 {NEEDS}",
        f"exceptions.toml (gone/**, F401): {UNTRACKED}",
        (
            "src/a.py:1: `# noqa` silences ruff; fix: change the code so ruff"
            " passes, or, if the rule can't apply, an exception for that rule"
            " with its reason"
        ),
        (
            "pyproject.toml: tool.pytest.addopts lacks `--a`; fix: add `--a` to"
            " tool.pytest.addopts, or, if it can't apply, a"
            " `drift:tool.pytest.addopts:--a` exception with its reason"
        ),
        "Found 4 issues",
    )
    assert outcome.status == 1
    assert outcome.findings == (
        Finding(
            "drift:tool.pytest.addopts:--a",
            (
                "tool.pytest.addopts lacks `--a`; fix: add `--a` to"
                " tool.pytest.addopts, or, if it can't apply, a"
                " `drift:tool.pytest.addopts:--a` exception with its reason"
            ),
            "pyproject.toml",
        ),
    )


def test_policy_reports_a_comment_as_a_finding_at_its_line() -> None:
    texts = {"pyproject.toml": "", "src/a:b.py": "x = 1\ny = 2  # note\n"}
    outcome = run(Policy(PYTHON, STD, FrozenList(("src/a:b.py",))), texts)
    (line, _) = lines(outcome)
    assert line.startswith("src/a:b.py:2: comment; ")
    assert outcome.findings == (
        Finding(
            "comment", line.removeprefix("src/a:b.py:2: "), "src/a:b.py", 2
        ),
    )


def test_paths_name_the_definitions_of_excepted_slop_rules() -> None:
    texts = {
        "exceptions.toml": entry("src/a.py", "slop:for-range-len")
        + entry("src/a.py", "STR001")
        + entry("src/a.py", "slop:no-such-rule")
        + entry("src/b.py", "slop:for-range-len")
    }
    policy = Policy(PYTHON, STD, FrozenList(("src/a.py",)))
    found = paths(policy, load(required(texts, "exceptions.toml")))
    assert found[-2:] == (
        f"{PY}/config/slop/rules/for-range-len.yml",
        f"{PY}/config/slop/rules/no-such-rule.yml",
    )


@pytest.mark.parametrize(
    "rule_id", ["for-range-len", "'for-range-len'", '"for-range-len"']
)
def test_policy_validates_slop_and_structure_rules_against_their_definitions(
    rule_id: str,
) -> None:
    texts = {
        "exceptions.toml": entry("src/a.py", "slop:for-range-len")
        + entry("src/a.py", "slop:no-such-rule")
        + entry("src/a.py", "STR001")
        + entry("src/a.py", "STR002:Class.method")
        + entry("src/a.py", "STR009"),
        "src/a.py": "x = 1\n",
        f"{PY}/config/slop/rules/for-range-len.yml": f"id: {rule_id}\nseverity: warning\n",
    }
    outcome = run(Policy(PYTHON, STD, FrozenList(("src/a.py",))), texts)
    assert lines(outcome) == (
        f"exceptions.toml (src/a.py, slop:no-such-rule): {UNKNOWN_PYTHON}",
        f"exceptions.toml (src/a.py, STR009): {UNKNOWN_PYTHON}",
        "Found 2 issues",
    )


def test_policy_validates_slop_and_structure_paths() -> None:
    texts = {
        "exceptions.toml": entry("src/a.py", "slop:for-range-len")
        + entry("src/a.py", "STR001")
        + entry("gone.py", "slop:for-range-len")
        + entry("gone.py", "STR002"),
        "src/a.py": "x = 1\n",
        f"{PY}/config/slop/rules/for-range-len.yml": "id: for-range-len\n",
    }
    outcome = run(Policy(PYTHON, STD, FrozenList(("src/a.py",))), texts)
    assert lines(outcome) == (
        f"exceptions.toml (gone.py, slop:for-range-len): {UNTRACKED}",
        f"exceptions.toml (gone.py, STR002): {UNTRACKED}",
        "Found 2 issues",
    )


def drift_excepted(
    language: str, rule: str, texts: Mapping[str, str]
) -> FrozenList[str]:
    excepted = {"exceptions.toml": entry("**", rule), **texts}
    files = tuple(path for path in texts if path != "exceptions.toml")
    return lines(
        run(
            Policy(required(CONFIGURATIONS, language), STD, FrozenList(files)),
            excepted,
        )
    )


def test_a_drift_exception_no_longer_allows_all() -> None:
    found = drift_excepted(
        "python",
        "drift:__all__",
        {"src/extra.py": '__all__ = ("never_called",)\n'},
    )
    assert found == (
        f"exceptions.toml (**, drift:__all__): {STALE}",
        (
            "src/extra.py: __all__ would keep its names out of unused; fix:"
            " remove __all__, or name a library's public items in an `unused`"
            " exception"
        ),
        "Found 2 issues",
    )


def test_a_drift_exception_no_longer_allows_an_import_alias() -> None:
    found = drift_excepted(
        "python",
        "drift:import-alias",
        {"src/extra.py": "import json as json\n"},
    )
    first, second, _ = found
    assert first == f"exceptions.toml (**, drift:import-alias): {STALE}"
    assert second.startswith("src/extra.py: `json as json` would keep")


def test_a_drift_exception_no_longer_allows_a_vulture_config() -> None:
    found = drift_excepted(
        "python",
        "drift:tool.vulture",
        {"pyproject.toml": '[tool.vulture]\nignore_names = ["kept"]\n'},
    )
    assert found == (
        f"exceptions.toml (**, drift:tool.vulture): {STALE}",
        (
            "pyproject.toml: tool.vulture would take code out of unused, and"
            " vulture never reads it; fix: remove tool.vulture, or name the"
            " items it kept in an `unused` exception"
        ),
        "Found 2 issues",
    )


def test_a_drift_exception_that_covers_a_drift_is_not_stale() -> None:
    texts = {
        "exceptions.toml": entry(
            "pyproject.toml", "drift:tool.pytest.addopts:--a"
        ),
        "pyproject.toml": "",
        f"{PY}/config/pyproject.toml": '[tool.pytest]\naddopts = ["--a"]\n',
    }
    outcome = run(Policy(PYTHON, STD, FrozenList(("pyproject.toml",))), texts)
    assert outcome == Outcome(FrozenList(("All checks passed",)), 0)


def test_a_drift_exception_that_covers_no_drift_fails_as_stale() -> None:
    texts = {
        "exceptions.toml": entry(
            "pyproject.toml", "drift:tool.pytest.addopts:--a"
        ),
        "pyproject.toml": '[tool.pytest]\naddopts = ["--a"]\n',
        f"{PY}/config/pyproject.toml": '[tool.pytest]\naddopts = ["--a"]\n',
    }
    outcome = run(Policy(PYTHON, STD, FrozenList(("pyproject.toml",))), texts)
    assert lines(outcome) == (
        (
            f"exceptions.toml (pyproject.toml, drift:tool.pytest.addopts:--a): {STALE}"
        ),
        "Found 1 issues",
    )


@pytest.mark.parametrize(
    "definition",
    [
        "id: another-rule\n",
        'id: "another-rule"\n',
        "id: [for-range-len\n",
        "id: 1\n",
    ],
)
def test_policy_rejects_a_slop_definition_without_the_excepted_id(
    definition: str,
) -> None:
    texts = {
        "exceptions.toml": entry("src/a.py", "slop:for-range-len"),
        "src/a.py": "x = 1\n",
        f"{PY}/config/slop/rules/for-range-len.yml": definition,
    }
    assert lines(
        run(Policy(PYTHON, STD, FrozenList(("src/a.py",))), texts)
    ) == (
        f"exceptions.toml (src/a.py, slop:for-range-len): {UNKNOWN_PYTHON}",
        "Found 1 issues",
    )


def test_policy_rejects_malformed_reserved_python_keys() -> None:
    notes = {
        "exceptions.toml": entry("src/a.py", "STR001:")
        + entry("src/a.py", "slop:bogus.rule")
        + entry("src/a.py", "E501")
        + entry("src/a.py", "simplify-boolean-expression"),
        "src/a.py": "x = 1\n",
    }
    assert lines(
        run(Policy(PYTHON, STD, FrozenList(("src/a.py",))), notes)
    ) == (
        f"exceptions.toml (src/a.py, STR001:): {UNKNOWN_PYTHON}",
        f"exceptions.toml (src/a.py, slop:bogus.rule): {UNKNOWN_PYTHON}",
        "Found 2 issues",
    )


@pytest.mark.parametrize(
    ("language", "path", "source"), [("python", "a.py", "x = 1")]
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


def test_a_comment_exception_covers_a_path_holding_a_colon() -> None:
    path = "src/odd:name.py"
    outcome = run(
        Policy(PYTHON, STD, FrozenList((path,))),
        {"exceptions.toml": entry(path, "comment"), path: "x = 1\n# note\n"},
    )
    assert outcome == Outcome(FrozenList(("All checks passed",)), 0)


def test_a_python_flaky_exception_names_a_tracked_path() -> None:
    python = run(
        Policy(PYTHON, STD, FrozenList()),
        {"exceptions.toml": entry("test_x", "flaky")},
    )
    first_line, *_ = lines(python)
    assert first_line == (f"exceptions.toml (test_x, flaky): {UNTRACKED}")


def test_policy_honors_path_scoped_format_exception() -> None:
    source = "path.write_text(','.join(columns))\n"
    outcome = run(
        Policy(
            PYTHON, "/standards", FrozenList(("external.py", "internal.py"))
        ),
        {
            "exceptions.toml": entry(
                "external.py",
                "record-format",
                "vendor requires delimited input",
            ),
            "external.py": source,
            "internal.py": source,
        },
    )
    assert outcome.status == 1
    assert outcome.lines == (
        (
            "internal.py:1: [record-format] handwritten delimited file record;"
            " fix: use a codec with a declared record type"
        ),
        "Found 1 issues",
    )
