import json

import pytest

from checks.base.schema import InvalidInputError, JsonValue, Malformed
from checks.base.values import required
from checks.rules.typescript.tsgolint import (
    Evidence,
    HeadlessPayload,
    MergedConfig,
    Overlay,
    ResolvedConfig,
    compiler_scope,
    overlay,
)
from tests.helpers import decode_json

INCLUDED = "included.json"
RESOLVED = "resolved.json"
BOTH = "Compiler scope requires both the included files and resolved config"


def test_a_compiler_scope_holds_both_evidence_paths() -> None:
    assert compiler_scope(INCLUDED, RESOLVED) == Evidence(INCLUDED, RESOLVED)


@pytest.mark.parametrize(
    ("included", "resolved"),
    [
        (None, None),
        ("", ""),
        (INCLUDED, None),
        (None, RESOLVED),
        (INCLUDED, ""),
        ("", RESOLVED),
    ],
)
def test_missing_evidence_is_refused(
    included: str | None, resolved: str | None
) -> None:
    with pytest.raises(InvalidInputError) as refused:
        _ = compiler_scope(included, resolved)
    assert str(refused.value) == BOTH


MERGED: MergedConfig = {
    "extends": ["/p/./tsconfig.json", "/s/base.json"],
    "compilerOptions": {"typeRoots": ["/p/node_modules/@types"]},
}
ORIGINAL = "/p/tsconfig.standards-original.json"
ROOT_FILES = ("src/a.ts", "/p/pkg/src/b.ts", "/p/top.ts", "/q/z.ts")
PAYLOAD: HeadlessPayload = {
    "version": 2,
    "configs": [
        {"file_paths": [*ROOT_FILES, "other/c.ts"], "rules": [{"name": "r"}]},
        {"file_paths": ["other/d.ts"], "rules": []},
        {"file_paths": ["/p/top.ts"], "rules": []},
    ],
    "source_overrides": {"/p/x.ts": "x"},
    "report_syntactic": True,
    "report_semantic": False,
}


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
        "/p/tsconfig.json": json.dumps(extended),
        ORIGINAL: '{"include": ["src"]}',
    }
    redirect = json.dumps({
        "files": [],
        "references": [{"path": "/p/tsconfig.json"}],
    })
    files = ["/p/src/a.ts", "/p/env.d.ts", "/p/pkg/src/b.ts", "/p/top.ts"]
    root = json.dumps({
        **PAYLOAD,
        "configs": [
            {"file_paths": [*ROOT_FILES], "rules": [{"name": "r"}]},
            {"file_paths": ["/p/top.ts"], "rules": []},
        ],
        "source_overrides": {
            **overrides,
            "/p/src/tsconfig.json": redirect,
            "/p/pkg/src/tsconfig.json": redirect,
            "/p/tsconfig.json": json.dumps({
                **extended,
                "include": [],
                "files": [*files, "/q/z.ts"],
            }),
        },
    })
    other = json.dumps({
        **PAYLOAD,
        "configs": [
            {"file_paths": ["other/c.ts"], "rules": [{"name": "r"}]},
            {"file_paths": ["other/d.ts"], "rules": []},
        ],
        "source_overrides": overrides,
    })
    resolved: ResolvedConfig = {"files": ["../p/src/a.ts", "../p/env.d.ts"]}
    assert overlay(given(resolved), PAYLOAD).lines == (root, other)


def sent_config(line: str) -> JsonValue:
    sent = decode_json(line, dict[str, JsonValue])
    overrides = decode_json(
        json.dumps(required(sent, "source_overrides")), dict[str, str]
    )
    return json.loads(required(overrides, "/p/tsconfig.json"))


def test_a_root_program_without_declared_files_lists_only_the_linted() -> None:
    payload: HeadlessPayload = {
        **PAYLOAD,
        "configs": [{"file_paths": ["/p/top.ts"], "rules": []}],
        "source_overrides": None,
    }
    (line,) = overlay(given({}), payload).lines
    assert sent_config(line) == {
        **MERGED,
        "extends": [ORIGINAL, "/s/base.json"],
        "include": [],
        "files": ["/p/top.ts"],
    }


def test_an_overlay_without_a_resolved_root_config_is_refused() -> None:
    with pytest.raises(InvalidInputError, match="bad"):
        _ = overlay(given(Malformed("bad")), PAYLOAD)


def test_an_overlay_without_root_files_leaves_the_resolved_config_unread() -> (
    None
):
    payload: HeadlessPayload = {
        **PAYLOAD,
        "configs": [{"file_paths": ["other/d.ts"], "rules": []}],
        "source_overrides": None,
    }
    assert overlay(given(Malformed("bad")), payload).lines == (
        json.dumps({
            **payload,
            "source_overrides": {
                "/p/tsconfig.json": json.dumps({
                    **MERGED,
                    "extends": [ORIGINAL, "/s/base.json"],
                }),
                ORIGINAL: '{"include": ["src"]}',
            },
        }),
    )
