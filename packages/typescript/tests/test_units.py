from json import dumps
lazy from collections.abc import Sequence

import pytest
from standards_runtime.collections import FrozenOrderedDict, FrozenOrderedSet
from standards_testkit.helpers import manifests
from standards_testkit.unit_keys import files_of

from standards_typescript.rules.typescript_format import workspace_format


@pytest.mark.parametrize(
    ("path", "manifest", "patterns"),
    [
        ("packages/.internal/package.json", '{"name":"ui"}', ["packages/*"]),
        ("packages/node_modules/package.json", '{"name":"ui"}', ["packages/*"]),
        ("packages/ui/package.json", '{"name":"core"}', ["packages/*"]),
        ("packages/ui/package.json", '{"name":42}', ["packages/*"]),
        ("packages/ui/package.json", "invalid", ["packages/*"]),
        ("packages/ui/package.json", '{"name":"ui"}', ["packages/**"]),
    ],
)
def test_typescript_format_keeps_unproven_members_on_the_workspace_key(
    path: str, manifest: str, patterns: Sequence[str]
) -> None:
    texts = FrozenOrderedDict({
        "package.json": dumps({"workspaces": patterns}),
        "packages/core/package.json": '{"name":"core"}',
        path: manifest,
    })
    files = files_of(FrozenOrderedDict((file, "a1") for file in texts))
    formatting = workspace_format(files, manifests=manifests(texts))
    workspace = FrozenOrderedSet((".",))
    assert FrozenOrderedSet(formatting.scopes) <= workspace
    assert FrozenOrderedSet(formatting.owners.values()) <= workspace
