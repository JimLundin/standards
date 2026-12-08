import json

import pytest
from checks.base.values import Outcome, required
from checks.rules.repository.policy import Policy, paths
from ordered.types import FrozenList, FrozenOrderedDict
from standards_testkit.fixes import assert_lines_name_the_fix
from standards_testkit.helpers import entry, lines, load

from standards_typescript.rules.drift import TYPESCRIPT
from tests.texts import policy_run as run

STD = "C:/standards"
CONFIGURATIONS = FrozenOrderedDict({"typescript": TYPESCRIPT})
UNTRACKED = (
    "path matches no tracked file; fix: point the path at a tracked file,"
    " or remove the entry"
)
STALE = "matches no drift; fix: remove the entry"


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


@pytest.mark.parametrize(
    ("language", "file", "probe"),
    [("typescript", "a.ts", 'console.debug("{tag}");')],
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
    ("language", "path", "source"),
    [("typescript", "a.ts", "export const x = 1;")],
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
