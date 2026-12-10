from json import dumps
from typing import Final

from checks.base.schema import Malformed
from standards_runtime.results import Err
from standards_testkit.helpers import ok

from standards_typescript.rules.tsgolint import (
    HeadlessPayload,
    MergedConfig,
    Overlay,
    ResolvedConfig,
    overlay,
)


def merged() -> MergedConfig:
    return {
        "extends": ["/p/./tsconfig.json", "/s/base.json"],
        "compilerOptions": {"typeRoots": ["/p/node_modules/@types"]},
    }


ORIGINAL: Final = "/p/tsconfig.standards-original.json"
ROOT_FILES: Final = ("src/a.ts", "/p/pkg/src/b.ts", "/p/top.ts", "/q/z.ts")


def headless() -> HeadlessPayload:
    return {
        "version": 2,
        "configs": [
            {
                "file_paths": [*ROOT_FILES, "other/c.ts"],
                "rules": [{"name": "r"}],
            },
            {"file_paths": ["other/d.ts"], "rules": []},
            {"file_paths": ["/p/top.ts"], "rules": []},
        ],
        "source_overrides": {"/p/x.ts": "x"},
        "report_syntactic": True,
        "report_semantic": False,
    }


MERGED: Final = merged()
PAYLOAD: Final = headless()


def given(resolved: ResolvedConfig | Malformed) -> Overlay:
    return Overlay(
        merged_path="/m/./merged.json",
        merged=MERGED,
        original='{"include": ["src"]}',
        included="/p/src/a.ts\n/p/pkg/src/b.ts\n/p/./top.ts\n/q/z.ts\n",
        resolved=resolved,
        cwd="/p",
    )


def test_the_overlay_scopes_the_root_program_apart_from_the_rest() -> None:
    extended = {**MERGED, "extends": [ORIGINAL, "/s/base.json"]}
    overrides = {
        "/p/x.ts": "x",
        "/p/tsconfig.json": dumps(extended),
        ORIGINAL: '{"include": ["src"]}',
    }
    redirect = dumps({
        "files": [],
        "references": [{"path": "/p/tsconfig.json"}],
    })
    files = ["/p/src/a.ts", "/p/env.d.ts", "/p/pkg/src/b.ts", "/p/top.ts"]
    root = dumps({
        **PAYLOAD,
        "configs": [
            {"file_paths": [*ROOT_FILES], "rules": [{"name": "r"}]},
            {"file_paths": ["/p/top.ts"], "rules": []},
        ],
        "source_overrides": {
            **overrides,
            "/p/src/tsconfig.json": redirect,
            "/p/pkg/src/tsconfig.json": redirect,
            "/p/tsconfig.json": dumps({
                **extended,
                "include": [],
                "files": [*files, "/q/z.ts"],
            }),
        },
    })
    other = dumps({
        **PAYLOAD,
        "configs": [
            {"file_paths": ["other/c.ts"], "rules": [{"name": "r"}]},
            {"file_paths": ["other/d.ts"], "rules": []},
        ],
        "source_overrides": overrides,
    })
    resolved: ResolvedConfig = {"files": ["../p/src/a.ts", "../p/env.d.ts"]}
    assert ok(overlay(given(resolved), headless=PAYLOAD)).lines == (root, other)


def test_a_root_program_without_declared_files_lists_only_the_linted() -> None:
    payload: HeadlessPayload = {
        **PAYLOAD,
        "configs": [{"file_paths": ["/p/top.ts"], "rules": []}],
        "source_overrides": None,
    }
    extended = {**MERGED, "extends": [ORIGINAL, "/s/base.json"]}
    assert ok(overlay(given({}), headless=payload)).lines == (
        dumps({
            **payload,
            "source_overrides": {
                "/p/tsconfig.json": dumps({
                    **extended,
                    "include": [],
                    "files": ["/p/top.ts"],
                }),
                ORIGINAL: '{"include": ["src"]}',
            },
        }),
    )


def test_an_overlay_without_a_resolved_root_config_is_refused() -> None:
    found = overlay(given(Malformed(message="bad")), headless=PAYLOAD)
    assert found == Err(error=Malformed(message="bad"))


def test_an_overlay_without_root_files_leaves_the_resolved_config_unread() -> (
    None
):
    payload: HeadlessPayload = {
        **PAYLOAD,
        "configs": [{"file_paths": ["other/d.ts"], "rules": []}],
        "source_overrides": None,
    }
    assert ok(
        overlay(given(Malformed(message="bad")), headless=payload)
    ).lines == (
        dumps({
            **payload,
            "source_overrides": {
                "/p/tsconfig.json": dumps({
                    **MERGED,
                    "extends": [ORIGINAL, "/s/base.json"],
                }),
                ORIGINAL: '{"include": ["src"]}',
            },
        }),
    )
