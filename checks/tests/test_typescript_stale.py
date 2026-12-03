import json
lazy from collections.abc import Mapping

import pytest
from ordered.types import FrozenList

from checks.base.decoding import DecodeError
from checks.base.exceptions import load
from checks.base.values import required
from checks.rules.repository import rust_shell
from checks.rules.typescript import typescript_mutation, typescript_stale
from checks.rules.typescript.typescript_mutation import MutationRun
from checks.rules.typescript.typescript_stale import Audit, LintAudit
from tests.helpers import entry, excepted
lazy from checks.base.values import Outcome

PATH = "src/a.ts"
GLOB = "src/*.ts"
EXCEPTIONS = "exceptions.toml"
MAIN = "main.json"
IMPORTS = "imports.json"
MAIN_FILES = "main-files"
IMPORT_FILES = "import-files"


def audited(texts: Mapping[str, str], *, imports: bool) -> LintAudit:
    return LintAudit(
        Audit(required(texts, MAIN), required(texts, MAIN_FILES)),
        Audit(required(texts, IMPORTS), required(texts, IMPORT_FILES))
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
    ran = MutationRun(
        required(texts, MAIN),
        required(texts, MAIN_FILES),
        cwd,
        files=FrozenList((PATH,)),
    )
    return typescript_mutation.mutation(ran, excepted(texts))


def shell(texts: Mapping[str, str]) -> tuple[Outcome, Outcome]:
    measures, exceptions = required(texts, MAIN), load(texts.get(EXCEPTIONS))
    return (
        rust_shell.typescript_run(measures, exceptions),
        rust_shell.typescript_share_run(measures, exceptions),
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
    with pytest.raises(DecodeError):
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
    assert typescript_stale.knip(reports, excepted(texts)).status == 0
    stale = typescript_stale.knip(
        (required(texts, MAIN), required(texts, MAIN)), excepted(texts)
    )
    assert stale.status == 1
    assert stale.lines == (
        "exceptions.toml (src/*.ts, unused): matches no finding; fix: remove the entry",
        "exceptions.toml (src/a.ts, unused): matches no finding; fix: remove the entry",
        "Found 2 issues",
    )
    assert typescript_stale.knip(reports, load("")).status == 0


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
