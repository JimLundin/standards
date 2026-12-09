import json
from dataclasses import replace
from typing import Final
lazy from collections.abc import Mapping

from checks.base.stale import shown
from checks.base.values import Outcome
from ordered.types import FrozenList, FrozenOrderedDict

from standards_typescript.rules.typescript_entry import mounts
from standards_typescript.rules.typescript_layers import Layer
from standards_typescript.rules.typescript_measure import Entry
from tests.texts import entry_run

SHELL: Final = "packages/shell"
UI: Final = "packages/ui"
ADMIN: Final = "packages/admin"
SHELL_MANIFEST: Final = '{"standards":{"layer":"shell"}}'
UI_MANIFEST: Final = '{"standards":{"layer":"ui"}}'
PACKAGES: Final = FrozenOrderedDict({
    f"{SHELL}/package.json": SHELL_MANIFEST,
    f"{UI}/package.json": UI_MANIFEST,
    f"{ADMIN}/package.json": UI_MANIFEST,
})


def entry(
    call: str,
    layer: str,
    root: str,
    location: tuple[str, int],
    *,
    provider: bool = False,
) -> str:
    path, line = location
    return json.dumps({
        "entry": call,
        "layer": layer,
        "line": line,
        "path": path,
        "root": root,
        "provider": provider,
    })


def run_main(path: str, line: int, root: str = SHELL) -> str:
    return entry("runMain", "shell", root, (path, line))


def create_root(root: str, path: str, line: int) -> str:
    return entry("createRoot", "ui", root, (path, line), provider=True)


FUNCTION: Final = json.dumps({
    "decisions": 1,
    "function": "main",
    "layer": "shell",
    "line": 1,
    "path": f"{SHELL}/main.ts",
    "root": SHELL,
})


def entered(*lines: str, packages: Mapping[str, str] = PACKAGES) -> Outcome:
    outcome = entry_run("\n".join(lines), packages)
    assert all(finding.rule == "entry" for finding in outcome.findings)
    assert FrozenList(map(shown, outcome.findings)) == outcome.lines[:-1]
    return replace(outcome, findings=FrozenList())


def test_one_run_main_and_one_provider_wrapped_root_per_ui_package_pass() -> (
    None
):
    assert entered(
        FUNCTION,
        run_main(f"{SHELL}/main.ts", 5),
        create_root(UI, f"{UI}/src/main.tsx", 4),
        create_root(ADMIN, f"{ADMIN}/src/main.tsx", 4),
    ) == Outcome(FrozenList(("1 runMain, 2 createRoot",)), 0)


def test_each_executable_shell_needs_one_start_even_if_another_starts_twice() -> (
    None
):
    other = "packages/worker"
    outcome = entered(
        run_main(f"{SHELL}/main.ts", 5),
        run_main(f"{SHELL}/src/other.ts", 3),
        packages={
            f"{SHELL}/package.json": SHELL_MANIFEST,
            f"{other}/package.json": SHELL_MANIFEST,
        },
    )
    assert outcome == Outcome(
        FrozenList((
            f"{SHELL}/main.ts:5: {SHELL} calls NodeRuntime.runMain 2 times (limit 1)",
            f"{SHELL}/src/other.ts:3: {SHELL} calls NodeRuntime.runMain 2 times (limit 1)",
            f"{other}/package.json: {other} requires one NodeRuntime.runMain",
            "Found 3 issues",
        )),
        1,
    )


def test_a_second_create_root_in_a_ui_package_fails() -> None:
    assert entered(
        create_root(UI, f"{UI}/src/main.tsx", 4),
        create_root(ADMIN, f"{ADMIN}/src/main.tsx", 4),
        create_root(UI, f"{UI}/src/other.tsx", 7),
        packages={
            f"{UI}/package.json": UI_MANIFEST,
            f"{ADMIN}/package.json": UI_MANIFEST,
        },
    ) == Outcome(
        FrozenList((
            f"{UI}/src/main.tsx:4: {UI} calls createRoot 2 times (limit 1)",
            f"{UI}/src/other.tsx:7: {UI} calls createRoot 2 times (limit 1)",
            "Found 2 issues",
        )),
        1,
    )


def test_a_root_outside_a_ui_package_cannot_satisfy_its_entry() -> None:
    outcome = entered(
        entry(
            "createRoot",
            "shell",
            SHELL,
            (f"{SHELL}/src/page.tsx", 2),
            provider=True,
        ),
        packages={f"{UI}/package.json": UI_MANIFEST},
    )
    assert outcome == Outcome(
        FrozenList((
            f"{UI}/package.json: {UI} requires one createRoot",
            "Found 1 issues",
        )),
        1,
    )


def test_a_shell_library_can_skip_starting_a_runtime() -> None:
    assert entered(
        FUNCTION,
        packages={
            f"{SHELL}/package.json": '{"standards":{"layer":"shell","library":true}}'
        },
    ) == Outcome(FrozenList(("0 runMain, 0 createRoot",)), 0)


def test_a_root_without_a_provider_fails() -> None:
    path = f"{UI}/src/main.tsx"
    assert entered(
        entry("createRoot", "ui", UI, (path, 5)),
        packages={f"{UI}/package.json": UI_MANIFEST},
    ) == Outcome(
        FrozenList((
            f"{path}:5: render RegistryProvider around the app",
            "Found 1 issues",
        )),
        1,
    )


def failure(layer: str, path: str) -> str:
    return json.dumps({
        "layer": layer,
        "root": SHELL,
        "path": path,
        "error": "cannot parse",
    })


def test_an_outer_file_the_measure_could_not_read_is_an_issue() -> None:
    assert entered(
        failure("shell", f"{SHELL}/a.ts"),
        failure("core", f"{SHELL}/b.ts"),
        failure("ui", f"{UI}/c.tsx"),
        run_main(f"{SHELL}/main.ts", 5),
        packages={f"{SHELL}/package.json": SHELL_MANIFEST},
    ) == Outcome(
        FrozenList((
            f"{SHELL}/a.ts: cannot parse",
            f"{UI}/c.tsx: cannot parse",
            "Found 2 issues",
        )),
        1,
    )


def test_the_root_package_counts_only_its_own_entries() -> None:
    packages = {
        "package.json": UI_MANIFEST,
        f"{SHELL}/package.json": SHELL_MANIFEST,
        "packages/core/package.json": '{"standards":{"layer":"core"}}',
    }
    assert entered(
        create_root(UI, f"{UI}/src/main.tsx", 4),
        run_main("main.ts", 2, "."),
        packages=packages,
    ) == Outcome(
        FrozenList((
            "package.json: . requires one createRoot",
            f"{SHELL}/package.json: {SHELL} requires one NodeRuntime.runMain",
            "Found 2 issues",
        )),
        1,
    )
    assert entered(
        create_root(".", "src/main.tsx", 4),
        run_main(f"{SHELL}/main.ts", 5),
        packages=packages,
    ) == Outcome(FrozenList(("1 runMain, 1 createRoot",)), 0)


def mount(
    root: str, *, layer: Layer = Layer.UI, call: str = "createRoot"
) -> Entry:
    return Entry(layer, root, f"{root}/main.tsx", 1, call, provider=True)


def test_a_ui_package_s_one_provider_wrapped_root_is_its_mount() -> None:
    items = (
        mount("a"),
        Entry(Layer.UI, "b", "b/main.tsx", 1, "createRoot"),
        mount("c"),
        mount("c"),
        mount("d", layer=Layer.SHELL),
        mount("e", call="runMain"),
        mount("f"),
        mount("f", layer=Layer.SHELL),
        mount("f", call="runMain"),
    )
    assert mounts(items) == ("a/main.tsx", "f/main.tsx")
