import json
lazy from collections.abc import Mapping

import pytest
from checks.base.git_index import File
from checks.base.schema import InvalidInputError, JsonValue
from checks.base.values import Finding, required
from ordered.types import FrozenList, FrozenOrderedDict
from standards_testkit.helpers import entry, excepted, load
lazy from checks.base.package_json import Manifests
lazy from checks.base.values import Outcome

from standards_typescript.rules import (
    typescript_layers,
    typescript_mutation,
    typescript_stale,
)
from standards_typescript.rules.typescript_layers import Layer, Mapped
from standards_typescript.rules.typescript_mutation import (
    INCREMENTAL,
    Incremental,
    MutationReport,
    MutationRun,
)
from tests.texts import (
    audit,
    lint_audit,
    mutation_run,
    stale_knip,
    typescript_run,
    typescript_share_run,
)
lazy from standards_typescript.rules.typescript_stale import LintAudit

PATH = "src/a.ts"
GLOB = "src/*.ts"
EXCEPTIONS = "exceptions.toml"
MAIN = "main.json"
IMPORTS = "imports.json"
MAIN_FILES = "main-files"
IMPORT_FILES = "import-files"


def audited(texts: Mapping[str, str], *, imports: bool) -> LintAudit:
    return lint_audit(
        audit(required(texts, MAIN), required(texts, MAIN_FILES)),
        audit(required(texts, IMPORTS), required(texts, IMPORT_FILES))
        if imports
        else None,
        texts.get("rules.json"),
    )


def linted(
    texts: Mapping[str, str], *files: str, imports: bool = False
) -> Outcome:
    audit = audited(texts, imports=imports)
    return typescript_stale.lint(audit, files, excepted(texts))


def mutated(texts: Mapping[str, str], cwd: str = "") -> Outcome:
    ran = mutation_run(
        required(texts, MAIN),
        required(texts, MAIN_FILES),
        cwd,
        FrozenList((PATH,)),
    )
    return typescript_mutation.mutation(ran, excepted(texts))


def shell(texts: Mapping[str, str]) -> tuple[Outcome, Outcome]:
    measures, exceptions = required(texts, MAIN), load(texts.get(EXCEPTIONS))
    return (
        typescript_run(measures, exceptions),
        typescript_share_run(measures, exceptions),
    )


def oxlint_report(*diagnostics: Mapping[str, str]) -> str:
    return json.dumps({"diagnostics": diagnostics})


def test_lint_and_purity_exceptions_each_need_a_matching_diagnostic() -> None:
    rules = entry(PATH, "lint/eslint/no-debugger") + entry(
        GLOB, "purity:some-package"
    )
    texts = {
        EXCEPTIONS: rules,
        MAIN: oxlint_report({
            "filename": PATH,
            "code": "eslint(no-debugger)",
            "message": "debugger",
        }),
        IMPORTS: oxlint_report({
            "filename": PATH,
            "code": "eslint(no-restricted-imports)",
            "message": "'some-package/fn' import is restricted from being used by a pattern.",
            "help": "the core imports only core packages, Effect's pure data modules and HTTP API and RPC definitions; another module takes a purity:<module> exception",
        }),
        MAIN_FILES: PATH,
        IMPORT_FILES: PATH,
    }
    assert linted(texts, PATH, imports=True).status == 0
    outcome = linted({**texts, MAIN: oxlint_report()}, PATH, imports=True)
    assert outcome.status == 1
    assert outcome.lines == (
        "exceptions.toml (src/a.ts, lint/eslint/no-debugger): matches no finding; fix: remove the entry",
        "Found 1 issues",
    )


def test_lint_audit_does_not_use_ignored_or_unparsed_files_as_evidence() -> (
    None
):
    skipped = "src/skipped.ts"
    texts = {
        EXCEPTIONS: entry(GLOB, "lint/eslint/no-debugger"),
        MAIN_FILES: PATH,
        MAIN: oxlint_report(),
    }
    assert linted(texts, PATH, skipped).status == 0
    syntax_error = oxlint_report({"filename": PATH, "message": "syntax error"})
    assert linted({**texts, MAIN: syntax_error}, PATH).status == 0


def test_an_incomplete_lint_report_fails_without_reporting_staleness() -> None:
    with pytest.raises(InvalidInputError):
        _ = linted(
            {
                EXCEPTIONS: entry(PATH, "lint/eslint/no-debugger"),
                MAIN_FILES: PATH,
                MAIN: "{}",
            },
            PATH,
        )


def test_knip_uses_findings_from_both_modes_for_a_broad_exception() -> None:
    texts = {
        EXCEPTIONS: entry(GLOB, "unused") + entry(PATH, "unused"),
        MAIN: '{"issues":[]}',
        IMPORTS: json.dumps({
            "issues": [{"file": PATH, "exports": [{"name": "f"}]}]
        }),
    }
    reports = (required(texts, MAIN), required(texts, IMPORTS))
    assert stale_knip(reports, excepted(texts)).status == 0
    stale = stale_knip(
        (required(texts, MAIN), required(texts, MAIN)), excepted(texts)
    )
    assert stale.status == 1
    assert stale.lines == (
        "exceptions.toml (src/*.ts, unused): matches no finding; fix: remove the entry",
        "exceptions.toml (src/a.ts, unused): matches no finding; fix: remove the entry",
        "Found 2 issues",
    )
    assert stale_knip(reports, load("")).status == 0


def test_surviving_mutants_keep_a_mutation_exception_live() -> None:
    texts = {
        EXCEPTIONS: entry(GLOB, "mutation"),
        MAIN_FILES: json.dumps([PATH]),
    }
    for status in ("Survived", "NoCoverage", "Killed"):
        report = json.dumps({
            "files": {PATH: {"mutants": [{"status": status}]}}
        })
        outcome = mutated({**texts, MAIN: report})
        assert outcome.status == (1 if status == "Killed" else 0)


def test_a_mutation_exception_stays_unjudged_when_its_file_is_outside_the_mutate_scope() -> (
    None
):
    texts = {
        EXCEPTIONS: entry(PATH, "mutation"),
        MAIN: '{"files":{}}',
        MAIN_FILES: "[]",
    }
    assert mutated(texts).status == 0
    done = mutated(
        {**texts, MAIN_FILES: json.dumps([f"/project/{PATH}"])}, "/project"
    )
    assert done.status == 1


def shell_record(path: str, decisions: int, layer: str = "shell") -> str:
    return json.dumps({
        "path": path,
        "layer": layer,
        "root": ".",
        "function": "run",
        "line": 1,
        "decisions": decisions,
    })


def test_shell_share_owns_a_glob_covering_both_the_manifest_and_sources() -> (
    None
):
    texts = {EXCEPTIONS: entry("**", "shell"), MAIN: shell_record(PATH, 3)}
    assert all(outcome.status == 0 for outcome in shell(texts))
    file, stale = shell({**texts, MAIN: shell_record(PATH, 1)})
    assert file.status == 0
    assert stale.status == 1
    assert "exceptions.toml (**, shell)" in next(iter(stale.lines))


def test_shell_file_and_manifest_exceptions_stay_live_until_their_finding_goes() -> (
    None
):
    texts = {
        EXCEPTIONS: entry(GLOB, "shell") + entry("package.json", "shell"),
        MAIN: shell_record(PATH, 20),
    }
    assert all(outcome.status == 0 for outcome in shell(texts))
    file, share = shell({**texts, MAIN: shell_record(PATH, 1)})
    assert file.status == share.status == 1
    assert "exceptions.toml (src/*.ts, shell)" in next(iter(file.lines))
    assert "exceptions.toml (package.json, shell)" in next(iter(share.lines))


def test_an_unmeasured_file_leaves_shell_share_liveness_unknown() -> None:
    texts = {
        EXCEPTIONS: entry(GLOB, "shell") + entry("package.json", "shell"),
        MAIN: json.dumps({
            "path": PATH,
            "root": ".",
            "layer": "shell",
            "error": "out of program",
        }),
    }
    assert all(outcome.status == 0 for outcome in shell(texts))


def test_untyped_lint_leaves_a_type_aware_exception_unjudged() -> None:
    rule = "lint/typescript/no-floating-promises"
    texts = {
        EXCEPTIONS: entry(PATH, rule),
        MAIN: oxlint_report(),
        MAIN_FILES: PATH,
        "rules.json": '[{"scope":"typescript","value":"no-floating-promises","type_aware":true}]',
    }
    assert linted(texts, PATH).status == 0
    typed = {key: text for key, text in texts.items() if key != "rules.json"}
    assert linted(typed, PATH).status == 1


def stale_lint(path: str, rule: str) -> str:
    return f"exceptions.toml ({path}, {rule}): matches no finding; fix: remove the entry"


LAYER_RULES = (
    "eslint(no-restricted-imports)",
    "eslint(no-restricted-globals)",
    "eslint(no-restricted-properties)",
)


def test_only_a_layer_exception_is_kept_live_by_the_imports_audit() -> None:
    codes = (*LAYER_RULES, "eslint(no-debugger)")
    texts = {
        EXCEPTIONS: "".join(
            entry(PATH, f"lint/{plugin}/{name.removesuffix(')')}")
            for plugin, name in (code.split("(") for code in codes)
        ),
        MAIN: oxlint_report(),
        MAIN_FILES: PATH,
        IMPORTS: oxlint_report(
            *(
                {"filename": PATH, "code": code, "message": "m"}
                for code in codes
            )
        ),
        IMPORT_FILES: PATH,
    }
    debugger = stale_lint(PATH, "lint/eslint/no-debugger")
    assert linted(texts, PATH, imports=True).lines == (
        debugger,
        "Found 1 issues",
    )
    unchecked = {**texts, IMPORTS: oxlint_report(), IMPORT_FILES: ""}
    assert linted(unchecked, PATH, imports=True).lines == (
        debugger,
        "Found 1 issues",
    )
    checked = {**unchecked, IMPORT_FILES: PATH}
    assert linted(checked, PATH, imports=True).lines == (
        debugger,
        *(
            stale_lint(PATH, f"lint/eslint/{rule}")
            for rule in (
                "no-restricted-imports",
                "no-restricted-globals",
                "no-restricted-properties",
            )
        ),
        "Found 4 issues",
    )


def test_knip_counts_only_an_issue_listing_something_besides_owners() -> None:
    texts = {EXCEPTIONS: entry(PATH, "unused")}
    issues: FrozenList[Mapping[str, JsonValue]] = FrozenList((
        {"file": PATH, "owners": [{"name": "team"}]},
        {"file": PATH, "exports": []},
        {"file": PATH, "exports": "f"},
    ))
    for issue in issues:
        report = json.dumps({"issues": [issue]})
        assert stale_knip((report,), excepted(texts)).lines == (
            stale_lint(PATH, "unused"),
            "Found 1 issues",
        )
    live = json.dumps({
        "issues": [{"file": f"./{PATH}", "owners": [], "types": ["T"]}]
    })
    assert stale_knip((live,), excepted(texts)).status == 0


def restricted(module: str, code: str = "eslint(no-restricted-imports)") -> str:
    return oxlint_report({
        "filename": PATH,
        "code": code,
        "message": f"'{module}' import is restricted from being used.",
        "help": typescript_layers.CORE,
    })


PURITY = "purity:some-package"


def test_a_core_import_diagnostic_keeps_its_purity_exception_live() -> None:
    texts = {
        EXCEPTIONS: entry(GLOB, PURITY),
        MAIN: restricted("some-package/fn"),
        MAIN_FILES: PATH,
    }
    assert linted(texts, PATH).status == 0
    stale = (stale_lint(GLOB, PURITY), "Found 1 issues")
    local = "purity:./local"
    assert linted(
        {**texts, EXCEPTIONS: entry(GLOB, local), MAIN: restricted("./local")},
        PATH,
    ).lines == (stale_lint(GLOB, local), "Found 1 issues")
    for report in (
        restricted("other-package"),
        restricted("some-package", "eslint(no-debugger)"),
        oxlint_report({
            "filename": PATH,
            "code": "eslint(no-restricted-imports)",
            "message": "'some-package' import is restricted.",
        }),
    ):
        assert linted({**texts, MAIN: report}, PATH).lines == stale


def test_a_restricted_import_judges_only_purity_exceptions() -> None:
    rule = "lint/eslint/no-restricted-imports"
    texts = {
        EXCEPTIONS: entry(PATH, rule) + entry(PATH, "purity:other"),
        MAIN: oxlint_report(),
        MAIN_FILES: PATH,
        IMPORTS: restricted("some-package"),
        IMPORT_FILES: PATH,
    }
    assert linted(texts, PATH, imports=True).lines == (
        stale_lint(PATH, "purity:other"),
        "Found 1 issues",
    )


def test_a_diagnostic_without_a_code_skips_only_its_own_file() -> None:
    texts = {
        EXCEPTIONS: entry(PATH, "lint/eslint/no-debugger"),
        MAIN: oxlint_report(
            {"filename": "src/b.ts", "message": "syntax error"},
            {"filename": PATH, "code": "eslint(no-debugger)", "message": "d"},
        ),
        MAIN_FILES: f"{PATH}\nsrc/b.ts",
    }
    assert linted(texts, PATH).status == 0


def test_an_unaudited_file_leaves_a_standard_exception_unjudged() -> None:
    skipped = "src/skipped.ts"
    texts = {
        EXCEPTIONS: entry(skipped, "lint/eslint/no-debugger"),
        MAIN: oxlint_report(),
        MAIN_FILES: PATH,
        IMPORTS: oxlint_report(),
        IMPORT_FILES: f"{PATH}\n{skipped}",
    }
    assert linted(texts, PATH, skipped, imports=True).status == 0


def mapped(layer: Layer, path: str) -> Mapped:
    return {"layer": layer, "folder": ".", "path": path}


def test_only_unmutated_core_files_leave_mutation_exceptions_unjudged() -> None:
    core, shell = "src/core.ts", "src/shell.ts"
    ran = MutationRun(
        MutationReport(FrozenOrderedDict()),
        (),
        "",
        FrozenList((
            FrozenList((mapped(Layer.CORE, core), mapped(Layer.SHELL, shell))),
        )),
    )
    texts = {EXCEPTIONS: entry(core, "mutation") + entry(shell, "mutation")}
    assert typescript_mutation.mutation(ran, excepted(texts)).lines == (
        stale_lint(shell, "mutation"),
        "Found 1 issues",
    )


def test_a_pending_mutant_leaves_its_file_unjudged() -> None:
    texts = {
        EXCEPTIONS: entry(PATH, "mutation"),
        MAIN_FILES: json.dumps([PATH]),
    }
    for status, lines in (
        ("Pending", ()),
        ("Killed", (stale_lint(PATH, "mutation"), "Found 1 issues")),
    ):
        report = json.dumps({
            "files": {f"./{PATH}": {"mutants": [{"status": status}]}}
        })
        assert mutated({**texts, MAIN: report}).lines == lines


OWNERS = FrozenOrderedDict({
    "packages/a/x.ts": "packages/a",
    "packages/b/y.ts": "packages/b",
    PATH: ".",
})


def test_each_package_keeps_the_incremental_results_of_its_own_files() -> None:
    ran = Incremental(
        {"packages/a/x.ts": 1, "packages/b/y.ts": 2, "c.ts": 3}, {"t.ts": 4}
    )
    split = typescript_mutation.split(ran, OWNERS, ("packages/a", "."))
    assert split.writes == {
        "reports/stryker-incremental-packages-a.json": json.dumps({
            "files": {"packages/a/x.ts": 1},
            "testFiles": {"t.ts": 4},
        }),
        "reports/stryker-incremental.json": json.dumps({
            "files": {"c.ts": 3},
            "testFiles": {"t.ts": 4},
        }),
    }
    merged = typescript_mutation.merged((
        Incremental({"a.ts": 1}, {"t.ts": 1}),
        Incremental({"b.ts": 2}),
    ))
    assert merged.writes == {
        INCREMENTAL: json.dumps({
            "files": {"a.ts": 1, "b.ts": 2},
            "testFiles": {"t.ts": 1},
        })
    }
    assert typescript_mutation.skipped(OWNERS, ("packages/a",)) == (
        "packages/b/y.ts",
        PATH,
    )


@pytest.mark.parametrize(
    ("paths", "passed"),
    [
        (("packages/a/x.ts",), (".", "packages/b")),
        (("packages/a/x.ts", EXCEPTIONS), ()),
        (("packages/a/x.ts", None), ()),
        ((), ()),
    ],
)
def test_a_package_passes_mutation_when_it_owns_no_finding(
    paths: FrozenList[str | None], passed: FrozenList[str]
) -> None:
    findings = FrozenList(
        Finding("stryker/Survived", "x", path) for path in paths
    )
    selected = (".", "packages/a", "packages/b")
    assert typescript_mutation.credited(findings, OWNERS, selected) == passed


MANIFESTS: Manifests = FrozenOrderedDict({
    "package.json": {"name": "root", "dependencies": {"core": "*"}},
    "packages/core/package.json": {
        "name": "core",
        "dependencies": {"effect": "1", "root": "*"},
    },
    "packages/shell/package.json": {
        "name": "shell",
        "devDependencies": {"core": "*"},
    },
    "packages/ui/package.json": {
        "name": "ui",
        "dependencies": {"core": "*"},
        "peerDependencies": {"shell": "*"},
    },
})
SCOPES = FrozenList((".", "packages/core", "packages/shell", "packages/ui"))
SCRIPTS = FrozenOrderedDict({
    "packages/core/src/a.ts": "packages/core",
    "packages/shell/src/b.ts": "packages/shell",
    "packages/ui/src/c.ts": "packages/ui",
    PATH: ".",
})
LISTED = FrozenList((
    *SCRIPTS,
    "package.json",
    "README.md",
    "reports/stryker-incremental.json",
    "reports/stryker-incremental-packages-ui.json",
))


def test_a_package_depends_on_the_workspace_packages_its_manifest_names() -> (
    None
):
    assert typescript_mutation.dependencies(MANIFESTS, SCOPES) == {
        ".": ("packages/core",),
        "packages/core": (),
        "packages/shell": ("packages/core",),
        "packages/ui": ("packages/core", "packages/shell"),
    }


def mutation_keys(edited: str) -> FrozenOrderedDict[str, str]:
    return typescript_mutation.package_inputs(
        FrozenList(File(path, str(path == edited)) for path in LISTED),
        SCRIPTS,
        MANIFESTS,
        SCOPES,
    )


@pytest.mark.parametrize(
    ("edited", "changed"),
    [
        ("packages/core/src/a.ts", SCOPES),
        ("packages/shell/src/b.ts", ("packages/shell", "packages/ui")),
        (PATH, (".",)),
        ("package.json", SCOPES),
        ("README.md", ()),
        ("reports/stryker-incremental.json", ()),
        ("reports/stryker-incremental-packages-ui.json", ()),
    ],
)
def test_an_edit_rekeys_its_package_and_the_packages_depending_on_it(
    edited: str, changed: FrozenList[str]
) -> None:
    before = mutation_keys("")
    after = mutation_keys(edited)
    assert tuple(before) == SCOPES
    assert (
        FrozenList(
            scope for scope in SCOPES if before.get(scope) != after.get(scope)
        )
        == changed
    )
