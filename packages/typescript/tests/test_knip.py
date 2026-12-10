from json import dumps
from re import search
from typing import Final
lazy from collections.abc import Mapping

from checks.base.schema import (
    EMPTY_MAPPING,
    JSON_TABLE,
    JSONC_TABLE,
    JsonValue,
    Malformed,
    Records,
    Wanted,
)
from checks.base.values import Finding, Outcome, required
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_testkit.helpers import (
    as_json,
    decode_json,
    entry,
    excepted,
    ok,
)

from standards_typescript.rules import knip
from standards_typescript.rules.config_data import json_table
from standards_typescript.rules.knip import KnipFields, KnipHint
from tests.texts import knip_run, refusal

WRITTEN: Final = "node_modules/.cache/standards/knip.json"
WRITTEN_TESTS: Final = "node_modules/.cache/standards/knip-tests.json"
TESTS: Final = (
    "**/test/**",
    "**/tests/**",
    "**/__tests__/**",
    "**/*.test.*",
    "**/*.spec.*",
)


def written(
    run_name: str, path: str, texts: Mapping[str, str]
) -> Mapping[str, object]:
    outcome = ok(
        knip_run(knip.KnipSetup(mode=run_name), texts, excepted(texts))
    )
    assert outcome.lines == (path,)
    return decode_json(
        required(outcome.writes, key=path), schema=dict[str, JsonValue]
    )


def production(texts: Mapping[str, str]) -> Mapping[str, object]:
    return written("production", WRITTEN, texts)


def production_refusal(texts: Mapping[str, str]) -> str:
    return refusal(
        knip_run(knip.KnipSetup(mode="production"), texts, excepted(texts))
    )


def test_knip_config_reads_the_knip_config_and_the_manifest() -> None:
    assert knip.FILES == ("knip.json", "knip.jsonc", "package.json")


def test_the_test_files_leave_production_as_ignored_files() -> None:
    assert required(production(EMPTY_MAPPING), key="ignoreFiles") == [*TESTS]


def test_production_reports_the_unused_exports_of_entry_files() -> None:
    assert (
        required(production(EMPTY_MAPPING), key="includeEntryExports") is True
    )


def test_the_project_s_config_stays_with_the_test_files_after_its_own() -> None:
    config = FrozenOrderedDict({
        "$schema": "s",
        "ignoreFiles": FrozenList(("scripts/**",)),
    })
    assert production(
        FrozenOrderedDict({"knip.jsonc": dumps(config, default=dict)})
    ) == FrozenOrderedDict({
        **config,
        "ignore": [],
        "workspaces": FrozenOrderedDict({
            ".": FrozenOrderedDict({"entry": []})
        }),
        "includeEntryExports": True,
        "ignoreFiles": ["scripts/**", *TESTS],
    })


def test_an_unused_exception_s_path_is_ignored_in_production() -> None:
    texts = FrozenOrderedDict({
        "knip.json": dumps(
            FrozenOrderedDict({"ignore": FrozenList(("dist/**",))}),
            default=dict,
        ),
        "exceptions.toml": entry("src/generated/**", rule="unused")
        + entry("src/a.ts", rule="lint/eslint/no-bitwise")
        + entry("pkg/a.py", rule="unused")
        + 'names = ["A.b"]\n',
    })
    assert production(texts) == FrozenOrderedDict({
        "ignore": ["dist/**", "src/generated/**"],
        "workspaces": FrozenOrderedDict({
            ".": FrozenOrderedDict({"entry": []})
        }),
        "includeEntryExports": True,
        "ignoreFiles": [*TESTS],
    })


def test_production_enters_each_workspace_only_through_its_declared_files() -> (
    None
):
    config = FrozenOrderedDict({
        "entry": FrozenList(("bin.ts!",)),
        "workspaces": FrozenOrderedDict({
            ".": FrozenOrderedDict({"entry": "tool.ts!"}),
            "packages/core": FrozenOrderedDict({
                "entry": FrozenList(("src/cli.ts!",))
            }),
            "tools/*": EMPTY_MAPPING,
        }),
    })
    manifest = FrozenOrderedDict({
        "workspaces": FrozenList(("./packages/*", "apps/*", "!apps/old"))
    })
    texts = FrozenOrderedDict({
        "knip.json": dumps(config, default=dict),
        "package.json": dumps(manifest, default=dict),
    })
    assert required(production(texts), key="workspaces") == FrozenOrderedDict({
        "packages/*": FrozenOrderedDict({"entry": []}),
        "apps/*": FrozenOrderedDict({"entry": []}),
        "packages/core": FrozenOrderedDict({"entry": ["src/cli.ts!"]}),
        "tools/*": FrozenOrderedDict({"entry": []}),
        ".": FrozenOrderedDict({"entry": ["bin.ts!", "tool.ts!"]}),
    })
    assert "entry" not in production(texts)


def test_production_reads_the_workspaces_of_a_manifest_s_packages() -> None:
    manifest = FrozenOrderedDict({
        "workspaces": FrozenOrderedDict({
            "packages": FrozenList(("packages/*",))
        })
    })
    assert required(
        production(
            FrozenOrderedDict({"package.json": dumps(manifest, default=dict)})
        ),
        key="workspaces",
    ) == FrozenOrderedDict({
        "packages/*": FrozenOrderedDict({"entry": []}),
        ".": FrozenOrderedDict({"entry": []}),
    })


def test_the_tests_run_ignores_the_exceptions_and_keeps_the_test_files() -> (
    None
):
    texts = FrozenOrderedDict({
        "knip.json": dumps(
            FrozenOrderedDict({"entry": FrozenList(("src/cli.ts",))}),
            default=dict,
        ),
        "exceptions.toml": entry("test/fixtures/**", rule="unused"),
    })
    assert written("tests", WRITTEN_TESTS, texts) == FrozenOrderedDict({
        "entry": ["src/cli.ts"],
        "ignore": ["test/fixtures/**"],
    })


def named(path: str, names: str) -> str:
    return entry(path, rule="unused") + f"names = {names}\n"


def ignoring(*names: str) -> Mapping[str, object]:
    return as_json(
        FrozenOrderedDict({
            "ignoreBinaries": FrozenList(names),
            "ignoreDependencies": FrozenList(names),
        })
    )


def test_a_name_on_the_root_package_json_is_ignored_at_the_root() -> None:
    texts = FrozenOrderedDict({
        "knip.json": dumps(
            FrozenOrderedDict({"entry": FrozenList(("src/cli.ts!",))}),
            default=dict,
        ),
        "exceptions.toml": named("package.json", '["wasm-pack"]'),
    })
    assert required(production(texts), key="workspaces") == FrozenOrderedDict({
        ".": FrozenOrderedDict({
            "entry": ["src/cli.ts!"],
            **ignoring("wasm-pack"),
        })
    })
    assert written("tests", WRITTEN_TESTS, texts) == FrozenOrderedDict({
        "ignore": [],
        "workspaces": FrozenOrderedDict({
            ".": FrozenOrderedDict({
                "entry": ["src/cli.ts!"],
                **ignoring("wasm-pack"),
            })
        }),
    })


def test_a_name_on_a_workspace_s_package_json_keeps_its_entries() -> None:
    config = as_json(
        FrozenOrderedDict({
            "workspaces": FrozenOrderedDict({
                "packages/*": FrozenOrderedDict({
                    "entry": FrozenList(("src/main.ts!",))
                })
            })
        })
    )
    texts = FrozenOrderedDict({
        "knip.json": dumps(config, default=dict),
        "package.json": dumps(
            FrozenOrderedDict({"workspaces": FrozenList(("packages/*",))}),
            default=dict,
        ),
        "exceptions.toml": named("packages/web/package.json", '["wasm-pack"]')
        + named("packages/web/package.json", '["cargo", "wasm-pack"]'),
    })
    ignored = as_json(
        FrozenOrderedDict({
            "entry": FrozenList(("src/main.ts!",)),
            **ignoring("wasm-pack", "cargo"),
        })
    )
    assert required(production(texts), key="workspaces") == FrozenOrderedDict({
        "packages/*": FrozenOrderedDict({"entry": ["src/main.ts!"]}),
        ".": FrozenOrderedDict({"entry": []}),
        "packages/web": ignored,
    })
    assert required(
        written("tests", WRITTEN_TESTS, texts), key="workspaces"
    ) == FrozenOrderedDict({
        **json_table(required(config, key="workspaces")),
        "packages/web": ignored,
    })


def hint(name: str, workspace: str | None, key: str) -> knip.KnipHint:
    if workspace is None:
        return KnipHint(type=key, identifier=name)
    return KnipHint(type=key, identifier=name, workspace=workspace)


HINTS: Final = (
    hint("[src/main.ts]", None, "entry-top-level"),
    hint("cargo", "packages/web", "ignoreDependencies"),
    hint("wasm-pack", "packages/web", "ignoreDependencies"),
    hint("pnpm", ".", "ignoreDependencies"),
    hint("cargo", "packages/web", "ignoreBinaries"),
    hint("pnpm", None, "ignoreBinaries"),
)


def test_a_name_knip_ignores_as_neither_finding_is_stale() -> None:
    texts = FrozenOrderedDict({
        "exceptions.toml": named(
            "packages/web/package.json", '["cargo", "wasm-pack"]'
        )
        + named("package.json", '["pnpm"]')
    })
    outcome = ok(knip.stale(HINTS, exceptions=excepted(texts)))
    assert outcome.lines == (
        (
            "exceptions.toml (packages/web/package.json): unused name `cargo`"
            " matches no finding; fix: remove it from `names`"
        ),
        (
            "exceptions.toml (package.json): unused name `pnpm` matches no"
            " finding; fix: remove it from `names`"
        ),
        "Found 2 issues",
    )
    assert outcome.status == 1
    assert outcome.findings == (
        Finding(
            rule="stale-exception",
            message=(
                "(packages/web/package.json) unused name `cargo` matches no"
                " finding; fix: remove it from `names`"
            ),
            path="exceptions.toml",
        ),
        Finding(
            rule="stale-exception",
            message=(
                "(package.json) unused name `pnpm` matches no finding; fix:"
                " remove it from `names`"
            ),
            path="exceptions.toml",
        ),
    )
    assert ok(knip.stale(HINTS[:2], exceptions=excepted(texts))) == Outcome()


def test_knip_reports_the_invalid_field_from_its_config() -> None:
    assert search(
        r"knip.json: Invalid data.*entry",
        production_refusal(FrozenOrderedDict({"knip.json": '{"entry":false}'})),
    )


def test_a_commented_knip_jsonc_is_read_and_a_commented_knip_json_refused() -> (
    None
):
    commented = '// kept\n{"ignore": ["gen/**"]}'
    assert required(
        production(FrozenOrderedDict({"knip.jsonc": commented})), key="ignore"
    ) == ["gen/**"]
    assert production_refusal(
        FrozenOrderedDict({"knip.json": commented})
    ).startswith("knip.json: ")


def test_the_config_s_fields_are_wanted_only_once_its_table_is_read() -> None:
    table = Wanted(schema=JSON_TABLE, text="{}")
    assert knip.config_wanted(EMPTY_MAPPING, records=FrozenOrderedDict()) == ()
    assert knip.config_wanted(
        FrozenOrderedDict({"knip.json": "{}"}), records=FrozenOrderedDict()
    ) == (table,)
    malformed: Records = FrozenOrderedDict({table: Malformed(message="bad")})
    assert knip.config_wanted(
        FrozenOrderedDict({"knip.json": "{}"}), records=malformed
    ) == (table,)
    assert knip.config_wanted(
        FrozenOrderedDict({"knip.json": "{}"}),
        records=FrozenOrderedDict({table: EMPTY_MAPPING}),
    ) == (table, Wanted(schema=knip.KNIP_FIELDS, text="{}"))
    jsonc = Wanted(schema=JSONC_TABLE, text="{}")
    assert knip.config_wanted(
        FrozenOrderedDict({"knip.jsonc": "{}"}), records=FrozenOrderedDict()
    ) == (jsonc,)


def test_a_project_without_a_knip_config_has_an_empty_knip_json() -> None:
    config = ok(knip.config_of(EMPTY_MAPPING, records=FrozenOrderedDict()))
    assert config == knip.Config(
        path="knip.json", table=EMPTY_MAPPING, fields=KnipFields()
    )


def test_the_refusals_name_each_pattern_that_hides_files() -> None:
    config: Mapping[str, JsonValue] = FrozenOrderedDict({
        "$schema": "s",
        "entry": FrozenList(("./src/cli.ts!", "src/gone.ts!", 3, "src/*.ts!")),
        "ignore": "gen/**",
        "workspaces": FrozenOrderedDict({
            "web": FrozenOrderedDict({"entry": "!main.ts"}),
            "api": "x",
        }),
    })
    assert knip.refusals(config, files=("src/cli.ts",)) == (
        knip.Refusal(
            where="entry",
            pattern="src/gone.ts!",
            problem="names the unlisted file",
            fix="name a file git lists, or remove it",
        ),
        knip.Refusal(
            where="entry",
            pattern="3",
            problem="lacks `!` on",
            fix="end it in `!`",
        ),
        knip.Refusal(
            where="entry",
            pattern="src/*.ts!",
            problem="has the wildcard",
            fix="remove it",
        ),
        knip.Refusal(
            where="ignore", pattern="gen/**", problem="sets", fix="remove it"
        ),
        knip.Refusal(
            where="workspaces.web.entry",
            pattern="!main.ts",
            problem="negates",
            fix="remove it",
        ),
    )


def test_a_name_s_workspace_takes_the_entries_of_its_deepest_pattern() -> None:
    config = as_json(
        FrozenOrderedDict({
            "workspaces": FrozenOrderedDict({
                "**/packages/*": FrozenOrderedDict({
                    "entry": FrozenList(("deep.ts!",))
                }),
                "packages/*": FrozenOrderedDict({
                    "entry": FrozenList(("shallow.ts!",))
                }),
            })
        })
    )
    texts = FrozenOrderedDict({
        "knip.json": dumps(config, default=dict),
        "exceptions.toml": named("packages/web/package.json", '["cargo"]')
        + named("apps/site/package.json", '["pnpm"]'),
    })
    assert required(
        written("tests", WRITTEN_TESTS, texts), key="workspaces"
    ) == FrozenOrderedDict({
        **json_table(required(config, key="workspaces")),
        "packages/web": FrozenOrderedDict({
            "entry": ["deep.ts!"],
            **ignoring("cargo"),
        }),
        "apps/site": ignoring("pnpm"),
    })


def test_a_manifest_s_workspaces_without_packages_list_no_workspace() -> None:
    manifest = FrozenOrderedDict({
        "workspaces": FrozenOrderedDict({"nohoist": FrozenList(("**/a",))})
    })
    assert required(
        production(
            FrozenOrderedDict({"package.json": dumps(manifest, default=dict)})
        ),
        key="workspaces",
    ) == FrozenOrderedDict({".": FrozenOrderedDict({"entry": []})})


def test_the_fallback_stryker_config_is_set_where_knip_reads_it() -> None:
    path = "node_modules/.cache/standards/stryker.config.json"
    setup = knip.KnipSetup(mode="tests", fallback=path)
    texts = FrozenOrderedDict({
        "knip.json": dumps(
            FrozenOrderedDict({"entry": FrozenList(("a.ts!",))}), default=dict
        )
    })
    outcome = ok(knip_run(setup, texts, excepted(texts)))
    assert decode_json(
        required(outcome.writes, key=WRITTEN_TESTS), schema=dict[str, JsonValue]
    ) == FrozenOrderedDict({
        "entry": ["a.ts!"],
        "ignore": [],
        "stryker": FrozenOrderedDict({"config": [path]}),
    })


def test_an_audit_writes_the_config_without_the_exceptions() -> None:
    texts = FrozenOrderedDict({
        "knip.json": dumps(
            FrozenOrderedDict({"ignore": FrozenList(("dist/**",))}),
            default=dict,
        ),
        "exceptions.toml": entry("src/generated/**", rule="unused")
        + named("package.json", '["pnpm"]'),
    })
    path = "node_modules/.cache/standards/knip-tests-audit.json"
    outcome = ok(
        knip_run(
            knip.KnipSetup(mode="tests", audit=True), texts, excepted(texts)
        )
    )
    assert outcome.lines == (path,)
    assert decode_json(
        required(outcome.writes, key=path), schema=dict[str, JsonValue]
    ) == FrozenOrderedDict({"ignore": ["dist/**"]})


def test_a_name_knip_ignores_outside_the_exceptions_names_its_workspace() -> (
    None
):
    hints = FrozenList(hint("pnpm", "apps/site", key) for key in knip.IGNORED)
    outcome = ok(knip.stale(hints, exceptions=excepted(EMPTY_MAPPING)))
    (finding,) = outcome.findings
    assert finding.message.startswith("(apps/site) unused name `pnpm`")
    assert outcome.lines == (
        (
            "exceptions.toml (apps/site): unused name `pnpm` matches no"
            " finding; fix: remove it from `names`"
        ),
        "Found 1 issues",
    )


def test_a_workspace_s_entries_are_read_under_its_folder() -> None:
    config: Mapping[str, JsonValue] = FrozenOrderedDict({
        "ignoreFiles": 3,
        "workspaces": FrozenOrderedDict({
            "packages/web": FrozenOrderedDict({
                "entry": FrozenList(("src/main.ts!", "src/gone.ts!"))
            })
        }),
    })
    assert knip.refusals(config, files=("packages/web/src/main.ts",)) == (
        knip.Refusal(
            where="ignoreFiles", pattern="3", problem="sets", fix="remove it"
        ),
        knip.Refusal(
            where="workspaces.packages/web.entry",
            pattern="src/gone.ts!",
            problem="names the unlisted file",
            fix="name a file git lists, or remove it",
        ),
    )
