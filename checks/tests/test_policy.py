import json
lazy from collections.abc import Mapping

import pytest
from ordered.types import FrozenList, FrozenOrderedDict
from standards_python.rules.drift import PYTHON
from standards_rust.rules.drift import RUST
from standards_testkit.fixes import (
    assert_lines_name_the_fix,
    assert_names_the_fix,
)
from standards_testkit.helpers import entry, lines, load
from standards_typescript.rules.drift import TYPESCRIPT, oxlint_validate
from standards_typescript.rules.typescript_config import (
    OxlintConfig,
    OxlintInspection,
)

from checks.base.schema import InvalidInputError
from checks.base.values import Outcome, required
from checks.rules.repository.policy import (
    INLINE_TESTS,
    WRAPPED_TESTS,
    Policy,
    paths,
)
from tests.helpers import CONFIGURATIONS
from tests.texts import policy_run as run

STD = "C:/standards"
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
            f"{STD}/python/pyproject.toml",
            f"{STD}/python/conftest.py",
        ))
    )


def test_policy_passes_a_clean_project() -> None:
    outcome = run(
        Policy(PYTHON, STD, FrozenList(("a.py",))), {"a.py": "x = 1\n"}
    )
    assert outcome == Outcome(FrozenList(("All checks passed",)), 0)


@pytest.mark.parametrize(
    ("language", "file", "probe"),
    [
        ("python", "a.py", 'print("{tag}")'),
        ("rust", "tests/a.rs", 'fn probe() {{ eprintln!("{tag}"); }}'),
        ("typescript", "a.ts", 'console.debug("{tag}");'),
    ],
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
        f"{STD}/python/pyproject.toml": '[tool.pytest]\naddopts = ["--a", "--b"]\n',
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
    python = run(
        Policy(PYTHON, STD, FrozenList()),
        {"exceptions.toml": entry("test_x", "flaky")},
    )
    first_line, *_ = lines(python)
    assert first_line == (f"exceptions.toml (test_x, flaky): {UNTRACKED}")


def test_policy_rejects_an_oxlint_exception_for_no_tracked_file() -> None:
    texts = {
        "exceptions.toml": entry("src/a.ts", "lint/eslint/no-bitwise")
        + entry("gone/*.ts", "lint/typescript/no-floating-promises")
    }
    outcome = run(Policy(TYPESCRIPT, STD, FrozenList(("src/a.ts",))), texts)
    assert lines(outcome) == (
        (
            "exceptions.toml (gone/*.ts, lint/typescript/no-floating-promises):"
            f" {UNTRACKED}"
        ),
        "Found 1 issues",
    )


RESOLVED = FrozenOrderedDict({
    "oxlint.config.ts": "/logs/project.json",
    "packages/typescript/config/oxlint.config.ts": "/logs/standard.json",
})


def test_paths_list_the_resolved_configs() -> None:
    policy = Policy(TYPESCRIPT, STD, FrozenList(("a.ts",)), RESOLVED)
    found = paths(policy, load(None))
    assert found[-2:] == ("/logs/project.json", "/logs/standard.json")
    assert "a.ts" in found


def test_policy_reports_drift_between_resolved_oxlint_configs() -> None:
    texts = {
        "oxlint.config.ts": (
            'import standard from "#standards/oxlint";\n'
            "export default { extends: [standard] };\n"
        ),
        "/logs/project.json": '{"rules": {"no-bitwise": "warn"}}',
        "/logs/standard.json": '{"rules": {"no-bitwise": "deny"}}',
    }
    outcome = run(Policy(TYPESCRIPT, STD, FrozenList(), RESOLVED), texts)
    first_line, *_ = lines(outcome)
    assert first_line == (
        "oxlint.config.ts: rules.eslint/no-bitwise is `warn`, weaker than"
        " `deny`; fix: set it to `deny`, or, if it can't apply, a"
        " `drift:rules.eslint/no-bitwise` exception with its reason"
    )


def test_a_resolved_config_s_file_may_hold_an_equals_sign() -> None:
    resolved = FrozenOrderedDict({"oxlint.config.ts": "/logs/a=b.json"})
    policy = Policy(TYPESCRIPT, STD, FrozenList(), resolved)
    *_, last_path = paths(policy, load(None))
    assert last_path == "/logs/a=b.json"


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
        f"{STD}/python/slop/rules/for-range-len.yml",
        f"{STD}/python/slop/rules/no-such-rule.yml",
    )


def test_paths_name_slop_definitions_for_python_alone() -> None:
    excepted = load(entry("src/a.rs", "slop:for-range-len"))
    policy = Policy(RUST, STD, FrozenList(("src/a.rs",)))
    assert not any("slop" in path for path in paths(policy, excepted))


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
        f"{STD}/python/slop/rules/for-range-len.yml": f"id: {rule_id}\nseverity: warning\n",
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
        f"{STD}/python/slop/rules/for-range-len.yml": "id: for-range-len\n",
    }
    outcome = run(Policy(PYTHON, STD, FrozenList(("src/a.py",))), texts)
    assert lines(outcome) == (
        f"exceptions.toml (gone.py, slop:for-range-len): {UNTRACKED}",
        f"exceptions.toml (gone.py, STR002): {UNTRACKED}",
        "Found 2 issues",
    )


def test_policy_ignores_attributes_outside_rust() -> None:
    texts = {
        "exceptions.toml": entry("a.ts", "lint/style/noVar"),
        "a.ts": '#[expect(clippy::a, reason = "x")]\n',
    }
    outcome = run(Policy(TYPESCRIPT, STD, FrozenList(("a.ts",))), texts)
    assert outcome == Outcome(FrozenList(("All checks passed",)), 0)


KNIP_FILES = ("src/a.ts", "src/cli.ts", "packages/core/src/main.ts")


def knip_findings(config: object, exceptions: str = "") -> FrozenList[str]:
    texts = {"knip.json": json.dumps(config), "exceptions.toml": exceptions}
    return lines(run(Policy(TYPESCRIPT, STD, FrozenList(KNIP_FILES)), texts))


def test_a_knip_negation_fails_exceptions_naming_its_key_and_pattern() -> None:
    found = knip_findings({
        "ignore": ["!src/**"],
        "workspaces": {"packages/core": {"ignoreFiles": ["!test/**"]}},
    })
    first, second, _ = found
    assert first.startswith("knip.json: ignore negates `!src/**`")
    assert second.startswith(
        "knip.json: workspaces.packages/core.ignoreFiles negates `!test/**`"
    )
    assert_lines_name_the_fix(found[1:2])


def test_a_knip_project_fails_exceptions_naming_its_pattern() -> None:
    found = knip_findings({
        "project": ["src/index.ts!"],
        "workspaces": {"packages/core": {"project": "lib/**!"}},
    })
    first, second, _ = found
    assert first.startswith("knip.json: project sets `src/index.ts!`")
    assert second.startswith(
        "knip.json: workspaces.packages/core.project sets `lib/**!`"
    )


def test_a_knip_entry_with_a_wildcard_fails_exceptions_naming_it() -> None:
    found = knip_findings({
        "entry": ["src/**/*.ts!", "src/cli.ts!"],
        "workspaces": {"packages/core": {"entry": ["src/main.{ts,tsx}"]}},
    })
    first, second, _ = found
    assert first.startswith("knip.json: entry has the wildcard `src/**/*.ts!`")
    workspace = "knip.json: workspaces.packages/core.entry"
    assert second.startswith(
        f"{workspace} has the wildcard `src/main.{{ts,tsx}}`"
    )


DEAD_ENTRY = (
    "knip.json: entry lacks `!` on `src/dead.ts`, which takes files out"
    " of the dead-code checks; fix: end it in `!`"
)


def test_a_knip_entry_without_a_production_suffix_fails_exceptions() -> None:
    found = knip_findings({
        "entry": ["src/dead.ts", "src/cli.ts!"],
        "workspaces": {"packages/core": {"entry": "src/main.ts"}},
    })
    first, second, _ = found
    assert first.startswith(DEAD_ENTRY)
    assert second.startswith(
        "knip.json: workspaces.packages/core.entry lacks `!` on `src/main.ts`"
    )


def test_a_knip_production_entry_naming_one_file_passes_exceptions() -> None:
    found = knip_findings({
        "entry": ["src/cli.ts!"],
        "workspaces": {"packages/core": {"entry": "src/main.ts!"}},
    })
    assert found == ("All checks passed",)


def test_a_knip_entry_naming_no_listed_file_fails_exceptions_naming_it() -> (
    None
):
    found = knip_findings({
        "entry": ["src/hidden.ts!"],
        "workspaces": {"packages/core": {"entry": "src/cli.ts!"}},
    })
    first, second, _ = found
    assert first.startswith(
        "knip.json: entry names the unlisted file `src/hidden.ts!`"
    )
    workspace = "knip.json: workspaces.packages/core.entry"
    assert second.startswith(
        f"{workspace} names the unlisted file `src/cli.ts!`"
    )


def test_a_pnpm_workspace_fails_exceptions_naming_it() -> None:
    texts = {"knip.json": "{}", "exceptions.toml": ""}
    files = (*KNIP_FILES, "pnpm-workspace.yaml")
    found = lines(run(Policy(TYPESCRIPT, STD, FrozenList(files)), texts))
    first, _ = found
    assert first.startswith("pnpm-workspace.yaml: declares pnpm workspaces")


def test_an_unused_exception_no_longer_allows_a_knip_negation() -> None:
    found = knip_findings({"project": ["!src/**!"]}, entry("src/**", "unused"))
    first, *_ = found
    assert first.startswith("knip.json: project negates `!src/**!`")


def test_a_workspace_knip_ignore_fails_exceptions_naming_it() -> None:
    found = knip_findings({
        "workspaces": {"packages/core": {"ignore": ["src/generated/**"]}}
    })
    first, _ = found
    assert first.startswith(
        "knip.json: workspaces.packages/core.ignore sets `src/generated/**`"
    )


def test_a_knip_rule_turning_an_issue_type_off_fails_exceptions() -> None:
    found = knip_findings({"rules": {"exports": "off"}})
    first, _ = found
    assert first.startswith('knip.json: rules sets `{"exports": "off"}`')


def test_every_knip_key_but_entry_fails_exceptions() -> None:
    found = knip_findings({
        "$schema": "https://unpkg.com/knip@6/schema.json",
        "ignoreDependencies": ["left-pad"],
        "ignoreExportsUsedInFile": True,
        "vitest": False,
        "workspaces": {"packages/core": {"entry": "src/main.ts!", "paths": {}}},
    })
    assert [
        prefix
        for prefix, _, _ in (line.partition(" sets ") for line in found[:-1])
    ] == [
        "knip.json: ignoreDependencies",
        "knip.json: ignoreExportsUsedInFile",
        "knip.json: vitest",
        "knip.json: workspaces.packages/core.paths",
    ]


def test_a_named_unused_exception_on_a_typescript_path_fails_exceptions() -> (
    None
):
    texts = {"exceptions.toml": entry("src/*", "unused") + 'names = ["kept"]\n'}
    found = lines(run(Policy(TYPESCRIPT, STD, FrozenList(KNIP_FILES)), texts))
    first, *_ = found
    assert first.startswith("exceptions.toml (src/*, unused): names items")
    assert "src/a.ts" in first


MANIFESTS = ("package.json", "packages/web/package.json")


def named_findings(path: str, names: str) -> FrozenList[str]:
    texts = {"exceptions.toml": entry(path, "unused") + f"names = {names}\n"}
    return lines(run(Policy(TYPESCRIPT, STD, FrozenList(MANIFESTS)), texts))


def test_a_named_unused_exception_on_one_package_json_passes_exceptions() -> (
    None
):
    found = named_findings("packages/web/package.json", '["wasm-pack"]')
    assert found == ("All checks passed",)


def test_a_named_unused_exception_on_a_package_json_pattern_fails() -> None:
    found = named_findings("**/package.json", '["wasm-pack"]')
    first, *_ = found
    assert first == (
        "exceptions.toml (**/package.json, unused): names a package.json's"
        " binaries and dependencies, which knip ignores in one workspace,"
        " and its path covers `package.json`, `packages/web/package.json`;"
        " fix: point the path at one package.json"
    )


def test_a_name_knip_would_read_as_a_pattern_fails_exceptions() -> None:
    found = named_findings("package.json", '["wasm-*"]')
    first, *_ = found
    assert first == (
        "exceptions.toml (package.json, unused): names `wasm-*`, which knip"
        " reads as a pattern; fix: name the binary or dependency exactly"
    )


def test_a_tracked_file_git_ignores_fails_exceptions_naming_it() -> None:
    files = FrozenList(("src/dead.ts",))
    policy = Policy(TYPESCRIPT, STD, files, ignored=files)
    outcome = run(policy, {"src/dead.ts": "export const a = 1;\n"})
    assert lines(outcome) == (
        (
            "src/dead.ts: git ignores this tracked file, which hides it from"
            " the checks; fix: stop ignoring it, or remove it from git"
        ),
        "Found 1 issues",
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


def test_a_drift_exception_no_longer_allows_a_knip_ignore() -> None:
    found = knip_findings(
        {"ignore": ["src/a.ts"]}, entry("knip.json", "drift:ignore:src/a.ts")
    )
    assert found == (
        f"exceptions.toml (knip.json, drift:ignore:src/a.ts): {STALE}",
        (
            "knip.json: ignore sets `src/a.ts`, which takes files out of the"
            " dead-code checks; fix: remove it, or, if they must stay out, an"
            " `unused` exception for them with its reason"
        ),
        "Found 2 issues",
    )
    assert_lines_name_the_fix(found[1:2])


def test_a_drift_exception_no_longer_allows_a_pnpm_workspace() -> None:
    texts = {
        "knip.json": "{}",
        "exceptions.toml": entry("**", "drift:pnpm-workspace.yaml"),
    }
    files = (*KNIP_FILES, "pnpm-workspace.yaml")
    found = lines(run(Policy(TYPESCRIPT, STD, FrozenList(files)), texts))
    first, second, _ = found
    assert first == (
        f"exceptions.toml (**, drift:pnpm-workspace.yaml): {STALE}"
    )
    assert second.startswith("pnpm-workspace.yaml: declares pnpm workspaces")


def test_a_drift_exception_that_covers_a_drift_is_not_stale() -> None:
    texts = {
        "exceptions.toml": entry(
            "pyproject.toml", "drift:tool.pytest.addopts:--a"
        ),
        "pyproject.toml": "",
        f"{STD}/python/pyproject.toml": '[tool.pytest]\naddopts = ["--a"]\n',
    }
    outcome = run(Policy(PYTHON, STD, FrozenList(("pyproject.toml",))), texts)
    assert outcome == Outcome(FrozenList(("All checks passed",)), 0)


def test_a_drift_exception_that_covers_no_drift_fails_as_stale() -> None:
    texts = {
        "exceptions.toml": entry(
            "pyproject.toml", "drift:tool.pytest.addopts:--a"
        ),
        "pyproject.toml": '[tool.pytest]\naddopts = ["--a"]\n',
        f"{STD}/python/pyproject.toml": '[tool.pytest]\naddopts = ["--a"]\n',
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
        f"{STD}/python/slop/rules/for-range-len.yml": definition,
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
    ("language", "path", "source"),
    [
        ("python", "a.py", "x = 1"),
        ("rust", "a.rs", "fn f() {}"),
        ("typescript", "a.ts", "export const x = 1;"),
    ],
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


EXTENDS = (
    "oxlint.config.ts: oxlint.config.ts doesn't extend the standard's; fix:"
)


def test_oxlint_validate_fails_a_config_that_extends_no_standard() -> None:
    outcome = oxlint_validate(
        OxlintInspection(extends_standard=False), load(None)
    )
    assert outcome.status == 1
    (line,) = outcome.lines
    assert line.startswith(EXTENDS)


def test_oxlint_validate_passes_an_excepted_or_extending_config() -> None:
    excepted = load(entry("oxlint.config.ts", "drift:extends"))
    clean = Outcome(FrozenList(), 0)
    assert (
        oxlint_validate(OxlintInspection(extends_standard=False), excepted)
        == clean
    )
    assert (
        oxlint_validate(OxlintInspection(extends_standard=True), load(None))
        == clean
    )


def test_oxlint_validate_names_the_standard_config_holding_a_bad_severity() -> (
    None
):
    bad = OxlintConfig(categories=FrozenOrderedDict({"style": "loud"}))
    inspection = OxlintInspection(extends_standard=True, standard=(bad,))
    with pytest.raises(
        InvalidInputError,
        match=r"^packages/typescript/config/oxlint\.config\.ts: categories\.style",
    ):
        _ = oxlint_validate(inspection, load(None))
