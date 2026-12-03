import json
lazy from collections.abc import Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedDict

from checks.core.tools import request
from checks.core.tools import run as execute
from checks.core.values import Inputs, Outcome, Request
from tests.helpers import inputs, ran, reads


def run(arguments: Sequence[str], given: Inputs) -> Outcome:
    return ran(request, execute, arguments, given)


RECORDS = "m.jsonl"
SHELL = "packages/shell"
UI = "packages/ui"
ADMIN = "packages/admin"
SHELL_MANIFEST = '{"standards":{"layer":"shell"}}'
UI_MANIFEST = '{"standards":{"layer":"ui"}}'
PACKAGES = FrozenOrderedDict({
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


FUNCTION = json.dumps({
    "decisions": 1,
    "function": "main",
    "layer": "shell",
    "line": 1,
    "path": f"{SHELL}/main.ts",
    "root": SHELL,
})


def entered(*lines: str, packages: Mapping[str, str] = PACKAGES) -> Outcome:
    return run(
        ("typescript-entry", RECORDS, *packages),
        inputs({RECORDS: "\n".join(lines), **packages}),
    )


def test_entry_reads_the_measurements_and_package_manifests() -> None:
    assert reads(
        request(("typescript-entry", RECORDS, *PACKAGES), Inputs())
    ) == Request(FrozenList((RECORDS, *PACKAGES)))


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
