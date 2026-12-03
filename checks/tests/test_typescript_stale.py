import json
lazy from collections.abc import Mapping, Sequence

import pytest

from checks.core.tools import request
from checks.core.tools import run as execute
from checks.core.values import InvalidInputError
from tests.helpers import entry, inputs, ran
lazy from checks.core.values import Inputs, Outcome


def run(arguments: Sequence[str], given: Inputs) -> Outcome:
    return ran(request, execute, arguments, given)


PATH = "src/a.ts"
GLOB = "src/*.ts"
EXCEPTIONS = "exceptions.toml"
MAIN = "main.json"
IMPORTS = "imports.json"
MAIN_FILES = "main-files"
IMPORT_FILES = "import-files"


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
    args = (
        "typescript-lint-stale",
        MAIN,
        MAIN_FILES,
        IMPORTS,
        IMPORT_FILES,
        f"--file={PATH}",
    )
    assert run(args, inputs(texts)).status == 0
    outcome = run(args, inputs({**texts, MAIN: oxlint_report()}))
    assert outcome.status == 1
    assert outcome.lines == (
        "exceptions.toml (src/a.ts, lint/eslint/no-debugger): matches no finding; fix: remove the entry",
        "Found 1 issues",
    )


def test_lint_audit_does_not_use_ignored_or_unparsed_files_as_evidence() -> (
    None
):
    skipped = "src/skipped.ts"
    args = (
        "typescript-lint-stale",
        MAIN,
        MAIN_FILES,
        f"--file={PATH}",
        f"--file={skipped}",
    )
    texts = {
        EXCEPTIONS: entry(GLOB, "lint/eslint/no-debugger"),
        MAIN_FILES: PATH,
        MAIN: oxlint_report(),
    }
    assert run(args, inputs(texts)).status == 0
    syntax_error = oxlint_report({"filename": PATH, "message": "syntax error"})
    assert run(args[:-1], inputs({**texts, MAIN: syntax_error})).status == 0


def test_an_incomplete_lint_report_fails_without_reporting_staleness() -> None:
    with pytest.raises(InvalidInputError):
        _ = run(
            ("typescript-lint-stale", MAIN, MAIN_FILES, f"--file={PATH}"),
            inputs({
                EXCEPTIONS: entry(PATH, "lint/eslint/no-debugger"),
                MAIN_FILES: PATH,
                MAIN: "{}",
            }),
        )


def test_knip_uses_findings_from_both_modes_for_a_broad_exception() -> None:
    texts = {
        EXCEPTIONS: entry(GLOB, "unused") + entry(PATH, "unused"),
        MAIN: '{"issues":[]}',
        IMPORTS: json.dumps({
            "issues": [{"file": PATH, "exports": [{"name": "f"}]}]
        }),
    }
    args = ("typescript-knip-stale", MAIN, IMPORTS)
    assert run(args, inputs(texts)).status == 0
    stale = run(args, inputs({**texts, IMPORTS: texts.get(MAIN, "")}))
    assert stale.status == 1
    assert stale.lines == (
        "exceptions.toml (src/*.ts, unused): matches no finding; fix: remove the entry",
        "exceptions.toml (src/a.ts, unused): matches no finding; fix: remove the entry",
        "Found 2 issues",
    )
    assert run(args, inputs({**texts, EXCEPTIONS: ""})).status == 0


def test_surviving_mutants_keep_a_mutation_exception_live() -> None:
    args = ("typescript-mutation-stale", MAIN, MAIN_FILES, f"--file={PATH}")
    texts = {
        EXCEPTIONS: entry(GLOB, "mutation"),
        MAIN_FILES: json.dumps([PATH]),
    }
    for status in ("Survived", "NoCoverage", "Killed"):
        report = json.dumps({
            "files": {PATH: {"mutants": [{"status": status}]}}
        })
        outcome = run(args, inputs({**texts, MAIN: report}))
        assert outcome.status == (1 if status == "Killed" else 0)


def test_a_mutation_exception_stays_unjudged_when_its_file_is_outside_the_mutate_scope() -> (
    None
):
    args = ("typescript-mutation-stale", MAIN, MAIN_FILES, f"--file={PATH}")
    texts = {
        EXCEPTIONS: entry(PATH, "mutation"),
        MAIN: '{"files":{}}',
        MAIN_FILES: "[]",
    }
    assert run(args, inputs(texts)).status == 0
    done = run(
        args,
        inputs(
            {**texts, MAIN_FILES: json.dumps([f"/project/{PATH}"])},
            cwd="/project",
        ),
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
    assert run(("typescript-shell", MAIN), inputs(texts)).status == 0
    assert run(("typescript-shell-share", MAIN), inputs(texts)).status == 0
    updated = inputs({**texts, MAIN: shell_record(PATH, 1)})
    assert run(("typescript-shell", MAIN), updated).status == 0
    stale = run(("typescript-shell-share", MAIN), updated)
    assert stale.status == 1
    assert "exceptions.toml (**, shell)" in next(iter(stale.lines))


def test_shell_file_and_manifest_exceptions_stay_live_until_their_finding_goes() -> (
    None
):
    texts = {
        EXCEPTIONS: entry(GLOB, "shell") + entry("package.json", "shell"),
        MAIN: shell_record(PATH, 20),
    }
    assert run(("typescript-shell", MAIN), inputs(texts)).status == 0
    assert run(("typescript-shell-share", MAIN), inputs(texts)).status == 0
    updated = inputs({**texts, MAIN: shell_record(PATH, 1)})
    file = run(("typescript-shell", MAIN), updated)
    share = run(("typescript-shell-share", MAIN), updated)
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
    assert run(("typescript-shell", MAIN), inputs(texts)).status == 0
    assert run(("typescript-shell-share", MAIN), inputs(texts)).status == 0


def test_untyped_lint_leaves_a_type_aware_exception_unjudged() -> None:
    args = ("typescript-lint-stale", MAIN, MAIN_FILES, f"--file={PATH}")
    rule = "lint/typescript/no-floating-promises"
    texts = {
        EXCEPTIONS: entry(PATH, rule),
        MAIN: oxlint_report(),
        MAIN_FILES: PATH,
        "rules.json": '[{"scope":"typescript","value":"no-floating-promises","type_aware":true}]',
    }
    assert run((*args, "--untyped-rules=rules.json"), inputs(texts)).status == 0
    assert run(args, inputs(texts)).status == 1
