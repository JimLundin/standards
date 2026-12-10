from json import dumps
from typing import Final
lazy from collections.abc import Mapping, Sequence

import pytest
from checks.base.mutation import Tally
from checks.base.package_json import PackageManifest
from checks.base.schema import EMPTY_MAPPING, JsonValue, Malformed
from checks.base.values import Finding, Outcome
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.results import Ok, Result
from standards_testkit.helpers import entry, excepted, load, ok
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.package_json import Manifests

from standards_typescript.rules import (
    typescript_layers,
    typescript_mutation,
    typescript_reach,
    typescript_stale,
)
from standards_typescript.rules.typescript_layers import Layer, Mapped
from standards_typescript.rules.typescript_mutation import (
    MutationReport,
    MutationRun,
)
from tests.texts import audit, lint_audit, mutation_run, refusal, stale_knip
lazy from standards_typescript.rules.typescript_stale import LintAudit

PATH: Final = "src/a.ts"
GLOB: Final = "src/*.ts"
EXCEPTIONS: Final = "exceptions.toml"
MAIN: Final = "main.json"
IMPORTS: Final = "imports.json"
MAIN_FILES: Final = "main-files"
IMPORT_FILES: Final = "import-files"


def audited(texts: Mapping[str, str], *, imports: bool) -> LintAudit:
    return lint_audit(
        audit(texts.get(MAIN, ""), texts.get(MAIN_FILES, "")),
        audit(texts.get(IMPORTS, ""), texts.get(IMPORT_FILES, ""))
        if imports
        else None,
        texts.get("rules.json"),
    )


def lint_result(
    texts: Mapping[str, str], *files: str, imports: bool = False
) -> Result[Outcome, Malformed]:
    audit = audited(texts, imports=imports)
    return typescript_stale.lint(audit, files=files, exceptions=excepted(texts))


def linted(
    texts: Mapping[str, str], *files: str, imports: bool = False
) -> Outcome:
    return ok(lint_result(texts, *files, imports=imports))


def mutated(texts: Mapping[str, str], cwd: str = "") -> Outcome:
    ran = mutation_run(
        texts.get(MAIN, ""), texts.get(MAIN_FILES, ""), cwd, FrozenList((PATH,))
    )
    return ok(typescript_mutation.mutation(ran, exceptions=excepted(texts)))


def stale_unused(reports: Sequence[str], exceptions: Exceptions) -> Outcome:
    return ok(stale_knip(reports, exceptions))


def oxlint_report(*diagnostics: Mapping[str, str]) -> str:
    return dumps(FrozenOrderedDict({"diagnostics": diagnostics}), default=dict)


def test_lint_and_purity_exceptions_each_need_a_matching_diagnostic() -> None:
    rules = entry(PATH, rule="lint/eslint/no-debugger") + entry(
        GLOB, rule="purity:some-package"
    )
    texts = FrozenOrderedDict({
        EXCEPTIONS: rules,
        MAIN: oxlint_report(
            FrozenOrderedDict({
                "filename": PATH,
                "code": "eslint(no-debugger)",
                "message": "debugger",
            })
        ),
        IMPORTS: oxlint_report(
            FrozenOrderedDict({
                "filename": PATH,
                "code": "eslint(no-restricted-imports)",
                "message": "'some-package/fn' import is restricted from being used by a pattern.",
                "help": "the core imports only core packages, Effect's pure data modules and HTTP API and RPC definitions; another module takes a purity:<module> exception",
            })
        ),
        MAIN_FILES: PATH,
        IMPORT_FILES: PATH,
    })
    assert linted(texts, PATH, imports=True).status == 0
    outcome = linted(
        FrozenOrderedDict({**texts, MAIN: oxlint_report()}), PATH, imports=True
    )
    assert outcome.status == 1
    assert outcome.lines == (
        "exceptions.toml (src/a.ts, lint/eslint/no-debugger): matches no finding; fix: remove the entry",
        "Found 1 issues",
    )


def test_lint_audit_does_not_use_ignored_or_unparsed_files_as_evidence() -> (
    None
):
    skipped = "src/skipped.ts"
    texts = FrozenOrderedDict({
        EXCEPTIONS: entry(GLOB, rule="lint/eslint/no-debugger"),
        MAIN_FILES: PATH,
        MAIN: oxlint_report(),
    })
    assert linted(texts, PATH, skipped).status == 0
    syntax_error = oxlint_report(
        FrozenOrderedDict({"filename": PATH, "message": "syntax error"})
    )
    assert (
        linted(FrozenOrderedDict({**texts, MAIN: syntax_error}), PATH).status
        == 0
    )


def test_an_incomplete_lint_report_fails_without_reporting_staleness() -> None:
    found = lint_result(
        FrozenOrderedDict({
            EXCEPTIONS: entry(PATH, rule="lint/eslint/no-debugger"),
            MAIN_FILES: PATH,
            MAIN: "{}",
        }),
        PATH,
    )
    assert refusal(found)


def test_knip_uses_findings_from_both_modes_for_a_broad_exception() -> None:
    texts = FrozenOrderedDict({
        EXCEPTIONS: entry(GLOB, rule="unused") + entry(PATH, rule="unused"),
        MAIN: '{"issues":[]}',
        IMPORTS: dumps(
            FrozenOrderedDict({
                "issues": FrozenList((
                    FrozenOrderedDict({
                        "file": PATH,
                        "exports": FrozenList((
                            FrozenOrderedDict({"name": "f"}),
                        )),
                    }),
                ))
            }),
            default=dict,
        ),
    })
    reports = (texts.get(MAIN, ""), texts.get(IMPORTS, ""))
    assert stale_unused(reports, excepted(texts)).status == 0
    stale = stale_unused(
        (texts.get(MAIN, ""), texts.get(MAIN, "")), excepted(texts)
    )
    assert stale.status == 1
    assert stale.lines == (
        "exceptions.toml (src/*.ts, unused): matches no finding; fix: remove the entry",
        "exceptions.toml (src/a.ts, unused): matches no finding; fix: remove the entry",
        "Found 2 issues",
    )
    assert stale_unused(reports, load("")).status == 0


def test_a_file_below_the_score_keeps_a_mutation_exception_live() -> None:
    texts = FrozenOrderedDict({
        EXCEPTIONS: entry(GLOB, rule="mutation"),
        MAIN_FILES: dumps(FrozenList((PATH,)), default=dict),
    })
    for statuses, status in (
        (("Survived",), 0),
        (("NoCoverage",), 0),
        (("Killed", "Killed", "Killed", "Survived"), 0),
        (("Killed",), 1),
        (("Killed", "Timeout", "Killed", "Killed", "Survived"), 1),
    ):
        mutants = FrozenList(
            FrozenOrderedDict({"status": found}) for found in statuses
        )
        report = dumps(
            FrozenOrderedDict({
                "files": FrozenOrderedDict({
                    PATH: FrozenOrderedDict({"mutants": mutants})
                })
            }),
            default=dict,
        )
        assert (
            mutated(FrozenOrderedDict({**texts, MAIN: report})).status == status
        )


def test_a_mutation_exception_stays_unjudged_when_its_file_is_outside_the_mutate_scope() -> (
    None
):
    texts = FrozenOrderedDict({
        EXCEPTIONS: entry(PATH, rule="mutation"),
        MAIN: '{"files":{}}',
        MAIN_FILES: "[]",
    })
    assert mutated(texts).status == 0
    done = mutated(
        FrozenOrderedDict({
            **texts,
            MAIN_FILES: dumps(FrozenList((f"/project/{PATH}",)), default=dict),
        }),
        "/project",
    )
    assert done.status == 1


def test_untyped_lint_leaves_a_type_aware_exception_unjudged() -> None:
    rule = "lint/typescript/no-floating-promises"
    texts = FrozenOrderedDict({
        EXCEPTIONS: entry(PATH, rule=rule),
        MAIN: oxlint_report(),
        MAIN_FILES: PATH,
        "rules.json": '[{"scope":"typescript","value":"no-floating-promises","type_aware":true}]',
    })
    assert linted(texts, PATH).status == 0
    typed = FrozenOrderedDict({
        key: text for key, text in texts.items() if key != "rules.json"
    })
    assert linted(typed, PATH).status == 1


def stale_lint(path: str, rule: str) -> str:
    return f"exceptions.toml ({path}, {rule}): matches no finding; fix: remove the entry"


LAYER_RULES: Final = (
    "eslint(no-restricted-imports)",
    "eslint(no-restricted-globals)",
    "eslint(no-restricted-properties)",
)


def test_only_a_layer_exception_is_kept_live_by_the_imports_audit() -> None:
    codes = (*LAYER_RULES, "eslint(no-debugger)")
    texts = FrozenOrderedDict({
        EXCEPTIONS: "".join(
            entry(PATH, rule=f"lint/{plugin}/{name.removesuffix(')')}")
            for plugin, name in (code.split("(") for code in codes)
        ),
        MAIN: oxlint_report(),
        MAIN_FILES: PATH,
        IMPORTS: oxlint_report(
            *(
                FrozenOrderedDict({
                    "filename": PATH,
                    "code": code,
                    "message": "m",
                })
                for code in codes
            )
        ),
        IMPORT_FILES: PATH,
    })
    debugger = stale_lint(PATH, "lint/eslint/no-debugger")
    assert linted(texts, PATH, imports=True).lines == (
        debugger,
        "Found 1 issues",
    )
    unchecked = FrozenOrderedDict({
        **texts,
        IMPORTS: oxlint_report(),
        IMPORT_FILES: "",
    })
    assert linted(unchecked, PATH, imports=True).lines == (
        debugger,
        "Found 1 issues",
    )
    checked = FrozenOrderedDict({**unchecked, IMPORT_FILES: PATH})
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
    texts = FrozenOrderedDict({EXCEPTIONS: entry(PATH, rule="unused")})
    issues: FrozenList[Mapping[str, JsonValue]] = FrozenList((
        FrozenOrderedDict({
            "file": PATH,
            "owners": FrozenList((FrozenOrderedDict({"name": "team"}),)),
        }),
        FrozenOrderedDict({"file": PATH, "exports": FrozenList()}),
        FrozenOrderedDict({"file": PATH, "exports": "f"}),
    ))
    for issue in issues:
        report = dumps(
            FrozenOrderedDict({"issues": FrozenList((issue,))}), default=dict
        )
        assert stale_unused((report,), excepted(texts)).lines == (
            stale_lint(PATH, "unused"),
            "Found 1 issues",
        )
    live = dumps(
        FrozenOrderedDict({
            "issues": FrozenList((
                FrozenOrderedDict({
                    "file": f"./{PATH}",
                    "owners": FrozenList(),
                    "types": FrozenList(("T",)),
                }),
            ))
        }),
        default=dict,
    )
    assert stale_unused((live,), excepted(texts)).status == 0


def restricted(module: str, code: str = "eslint(no-restricted-imports)") -> str:
    return oxlint_report(
        FrozenOrderedDict({
            "filename": PATH,
            "code": code,
            "message": f"'{module}' import is restricted from being used.",
            "help": typescript_layers.CORE,
        })
    )


PURITY: Final = "purity:some-package"


def test_a_core_import_diagnostic_keeps_its_purity_exception_live() -> None:
    texts = FrozenOrderedDict({
        EXCEPTIONS: entry(GLOB, rule=PURITY),
        MAIN: restricted("some-package/fn"),
        MAIN_FILES: PATH,
    })
    assert linted(texts, PATH).status == 0
    stale = (stale_lint(GLOB, PURITY), "Found 1 issues")
    local = "purity:./local"
    assert linted(
        FrozenOrderedDict({
            **texts,
            EXCEPTIONS: entry(GLOB, rule=local),
            MAIN: restricted("./local"),
        }),
        PATH,
    ).lines == (stale_lint(GLOB, local), "Found 1 issues")
    for report in (
        restricted("other-package"),
        restricted("some-package", "eslint(no-debugger)"),
        oxlint_report(
            FrozenOrderedDict({
                "filename": PATH,
                "code": "eslint(no-restricted-imports)",
                "message": "'some-package' import is restricted.",
            })
        ),
    ):
        assert (
            linted(FrozenOrderedDict({**texts, MAIN: report}), PATH).lines
            == stale
        )


def test_a_restricted_import_judges_only_purity_exceptions() -> None:
    rule = "lint/eslint/no-restricted-imports"
    texts = FrozenOrderedDict({
        EXCEPTIONS: entry(PATH, rule=rule) + entry(PATH, rule="purity:other"),
        MAIN: oxlint_report(),
        MAIN_FILES: PATH,
        IMPORTS: restricted("some-package"),
        IMPORT_FILES: PATH,
    })
    assert linted(texts, PATH, imports=True).lines == (
        stale_lint(PATH, "purity:other"),
        "Found 1 issues",
    )


def test_a_diagnostic_without_a_code_skips_only_its_own_file() -> None:
    texts = FrozenOrderedDict({
        EXCEPTIONS: entry(PATH, rule="lint/eslint/no-debugger"),
        MAIN: oxlint_report(
            FrozenOrderedDict({
                "filename": "src/b.ts",
                "message": "syntax error",
            }),
            FrozenOrderedDict({
                "filename": PATH,
                "code": "eslint(no-debugger)",
                "message": "d",
            }),
        ),
        MAIN_FILES: f"{PATH}\nsrc/b.ts",
    })
    assert linted(texts, PATH).status == 0


def test_an_unaudited_file_leaves_a_standard_exception_unjudged() -> None:
    skipped = "src/skipped.ts"
    texts = FrozenOrderedDict({
        EXCEPTIONS: entry(skipped, rule="lint/eslint/no-debugger"),
        MAIN: oxlint_report(),
        MAIN_FILES: PATH,
        IMPORTS: oxlint_report(),
        IMPORT_FILES: f"{PATH}\n{skipped}",
    })
    assert linted(texts, PATH, skipped, imports=True).status == 0


def mapped(layer: Layer, path: str) -> Mapped:
    return Mapped(layer=layer, folder=".", path=path)


def test_only_unmutated_core_files_leave_mutation_exceptions_unjudged() -> None:
    core, shell = "src/core.ts", "src/shell.ts"
    ran = MutationRun(
        report=Ok(value=MutationReport(files=FrozenOrderedDict())),
        scope=Ok(value=()),
        cwd="",
        layer_maps=FrozenList((
            Ok(
                value=FrozenList((
                    mapped(Layer.CORE, core),
                    mapped(Layer.SHELL, shell),
                ))
            ),
        )),
    )
    texts = FrozenOrderedDict({
        EXCEPTIONS: entry(core, rule="mutation") + entry(shell, rule="mutation")
    })
    assert ok(
        typescript_mutation.mutation(ran, exceptions=excepted(texts))
    ).lines == (stale_lint(shell, "mutation"), "Found 1 issues")


def test_a_pending_mutant_leaves_its_file_unjudged() -> None:
    texts = FrozenOrderedDict({
        EXCEPTIONS: entry(PATH, rule="mutation"),
        MAIN_FILES: dumps(FrozenList((PATH,)), default=dict),
    })
    for status, lines in (
        ("Pending", ()),
        ("Killed", (stale_lint(PATH, "mutation"), "Found 1 issues")),
    ):
        report = dumps(
            FrozenOrderedDict({
                "files": FrozenOrderedDict({
                    f"./{PATH}": FrozenOrderedDict({
                        "mutants": FrozenList((
                            FrozenOrderedDict({"status": status}),
                        ))
                    })
                })
            }),
            default=dict,
        )
        assert (
            mutated(FrozenOrderedDict({**texts, MAIN: report})).lines == lines
        )


@pytest.mark.parametrize(
    ("paths", "passed"),
    FrozenList((((), ("src/y.ts",)), ((EXCEPTIONS,), ()), ((None,), ()))),
)
def test_a_selected_script_passes_mutation_when_it_reaches_the_score(
    paths: Sequence[str | None], passed: Sequence[str]
) -> None:
    scores = FrozenOrderedDict({
        "src/x.ts": Tally(killed=3, survived=1),
        "src/y.ts": Tally(killed=4, survived=1),
    })
    findings = FrozenList(
        Finding(rule="stale", message="x", path=path) for path in paths
    )
    selected = ("src/x.ts", "src/y.ts")
    assert (
        typescript_mutation.credited(
            scores, findings=findings, selected=selected
        )
        == passed
    )
    assert (
        typescript_mutation.credited(
            EMPTY_MAPPING, findings=(), selected=selected
        )
        == ()
    )


def test_a_script_scores_its_counted_mutants() -> None:
    survivor = Finding(
        rule="stryker/Survived", message="x", path="src/x.ts", line=1
    )
    scores = FrozenOrderedDict({"src/x.ts": Tally(killed=4, survived=1)})
    outcome = typescript_mutation.scored(
        scores, survivors=(survivor,), status=0
    )
    assert outcome == Outcome(
        lines=FrozenList((
            "src/x.ts: kill score 80% (4 of 5 counted mutants killed) passes",
        )),
        findings=FrozenList((survivor,)),
    )
    assert typescript_mutation.scored(
        FrozenOrderedDict({"src/x.ts": Tally(killed=3, survived=1)}),
        survivors=(),
        status=0,
    ).status
    assert typescript_mutation.owned(
        (survivor,), selected=("src/x.ts", "src/y.ts")
    ) == FrozenOrderedDict({"src/x.ts": (survivor,), "src/y.ts": ()})


MANIFESTS: Final[Manifests] = FrozenOrderedDict({
    "package.json": Ok(
        value=PackageManifest(
            name="root", imports=FrozenOrderedDict({"#test/*": "./test/*.ts"})
        )
    ),
    "core/package.json": Ok(value=PackageManifest(name="@app/core")),
})
SCRIPTS: Final = FrozenOrderedDict({
    "src/a.ts": 'import { b } from "./b.js";\n',
    "src/b.ts": "export const b = 1;\n",
    "src/c.ts": 'export * from "@app/core";\n',
    "core/src/d.ts": "export const d = 1;\n",
    "test/helper.ts": 'export { b } from "../src/b";\n',
    "src/a.test.ts": 'import "./a.ts";\n',
    "src/b.test.ts": 'import "#test/helper";\nimport "effect";\n',
    "src/c.test.ts": 'import "./c.ts";\n',
    "src/dynamic.test.ts": 'await import("./a.ts");\n',
    "src/unmapped.test.ts": 'import "#nothing";\n',
})
SOURCES: Final = FrozenList((
    "src/a.ts",
    "src/b.ts",
    "src/c.ts",
    "core/src/d.ts",
))


def test_a_test_or_script_reaches_the_scripts_its_static_imports_resolve_to() -> (
    None
):
    tests = FrozenList(path for path in SCRIPTS if "test" in path)
    found = ok(
        typescript_reach.reached(
            SCRIPTS, manifests=MANIFESTS, sources=SOURCES, tests=tests
        )
    )
    assert found == FrozenOrderedDict({
        "test/helper.ts": ("src/b.ts",),
        "src/a.test.ts": ("src/a.ts", "src/b.ts"),
        "src/b.test.ts": ("src/b.ts",),
        "src/c.test.ts": ("src/c.ts", "core/src/d.ts"),
        "src/a.ts": ("src/a.ts", "src/b.ts"),
        "src/b.ts": ("src/b.ts",),
        "src/c.ts": ("src/c.ts", "core/src/d.ts"),
        "core/src/d.ts": ("core/src/d.ts",),
    })


@pytest.mark.parametrize(
    ("path", "expected"),
    FrozenList((
        ("src/a.ts", True),
        ("lib/b/c.ts", True),
        ("src/a.test.ts", False),
        ("main.ts", False),
    )),
)
def test_a_script_is_mutated_when_a_glob_and_no_negation_match_it(
    path: str, *, expected: bool
) -> None:
    globs = ("{src,lib}/**/*.ts", "!**/*.test.ts")
    assert typescript_mutation.mutated_by(path, globs=globs) is expected
