from dataclasses import replace
from functools import partial
from typing import Final, final
lazy from collections.abc import Mapping, Sequence

import pytest
from checks.base.git_index import File
from checks.plan import command_checks
from checks.plan.declaration import Check
from checks.plan.digests import (
    Context,
    digest,
    fingerprint,
    key,
    project_inputs,
)
from checks.plan.keys import Facts, keys
from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
from standards_runtime.records import record
from standards_runtime.results import Ok
from standards_testkit.check_keys import (
    CHECKS_TEXT,
    FILES,
    changed_keys,
    files_of,
    snapshot,
)
from standards_testkit.helpers import (
    PINS,
    entry,
    exception_document,
    load,
    load_command_checks,
    pinned,
)
from standards_testkit.keyed import TRUE
lazy from checks.base.pins import PinName, Pins
lazy from checks.base.sides import Language
lazy from checks.plan import declaration

from standards_rust.rules.cargo import workspace
from standards_rust.rules.inputs import (
    ProjectFiles,
    package_inputs,
    workspace_files,
)
from tests.test_attribution import METADATA, ROOT
from tests.texts import read_metadata

PACKAGE_CHECKS: Final = FrozenList(
    f"{check} {name}"
    for check in ("lint", "test")
    for name in ("proto", "client", "home", "app")
)
COMMAND_CHECK_SCOPED: Final = FrozenOrderedSet(("format",))


def scoped(found: ProjectFiles, _: declaration.Context) -> str | None:
    return project_inputs(found.rust_inputs, side=None, shared=found.shared)


@final
@record
class Given:
    language: Language = "rust"
    standards: str = "tree"
    toolchain: str = "cargo 1.95.0-nightly"
    generated: str = ""
    exceptions: str | None = None
    config: str = ""
    pins: Pins = PINS
    command_checks: str = CHECKS_TEXT
    metadata: str = METADATA


def labelled(
    files: Mapping[str, str], declared: Sequence[Check], given: Given
) -> FrozenOrderedDict[str, str]:
    metadata = read_metadata(given.metadata)
    packages = workspace(metadata)
    loaded = load_command_checks(
        given.command_checks,
        language=given.language,
        packages=FrozenList(package.name for package in packages),
    )
    found = workspace_files(
        files_of(files),
        metadata=metadata,
        packages=packages,
        loaded=loaded,
        exceptions=load(given.exceptions),
    )
    facts = Facts(
        language=given.language,
        standards=given.standards,
        toolchain=given.toolchain,
        generated=given.generated,
        packages=FrozenOrderedDict(found.packages),
        exceptions=exception_document(given.exceptions),
    )
    context = declaration.Context(
        project=ROOT,
        standards="/standards",
        pins=given.pins,
        snapshot=Ok(value=snapshot(files)),
        logs="/logs",
    )
    taken = keys(
        facts, context=context, declared=declared, command_checks=loaded
    )
    assert not taken.errors
    return FrozenOrderedDict(
        (f"{check} {scope}", check_key)
        for (check, scope), check_key in taken.keys.items()
    )


def rust_checks(
    files: Mapping[str, str], given: Given, projects: Sequence[str]
) -> FrozenList[Check]:
    metadata = read_metadata(given.metadata)
    packages = workspace(metadata)
    found = workspace_files(
        files_of(files),
        metadata=metadata,
        packages=packages,
        loaded=load_command_checks(
            given.command_checks,
            language="rust",
            packages=FrozenList(package.name for package in packages),
        ),
        exceptions=load(None),
    )
    return FrozenList((
        *(
            Check(
                name=check,
                scope="project",
                run=TRUE,
                inputs=partial(scoped, found)
                if check in COMMAND_CHECK_SCOPED
                else None,
            )
            for check in projects
        ),
        Check(
            name="lint", scope="packages", run=TRUE, tools=FrozenList(("RUST",))
        ),
        Check(
            name="test",
            scope="packages",
            run=TRUE,
            tools=FrozenList(("NEXTEST",)),
        ),
    ))


def keyed(
    files: Mapping[str, str] = FILES,
    *,
    given: Given | None = None,
    projects: Sequence[str] = ("exceptions", "format"),
    lint: str = "clippy 0.1.95",
) -> FrozenOrderedDict[str, str]:
    chosen = given or Given()
    tools: FrozenOrderedDict[PinName, str] = FrozenOrderedDict({
        "RUST": lint,
        "NEXTEST": "cargo-nextest 0.9.100",
    })
    linted = replace(chosen, pins=pinned(tools, base=chosen.pins))
    return labelled(files, rust_checks(files, linted, projects), linted)


def edited(*paths: str) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(
        (path, "f" if path in paths else blob) for path, blob in FILES.items()
    )


def rerun(*paths: str) -> FrozenList[str]:
    return changed_keys(keyed(), after=keyed(edited(*paths)))


PROJECT_CHECKS: Final = ("exceptions .", "format .")


def test_each_check_runs_over_the_project_or_each_package() -> None:
    assert FrozenList(keyed()) == (
        "exceptions .",
        "format .",
        *PACKAGE_CHECKS,
        "command scrub",
        "command wasm",
        "command browser",
    )


def test_each_declared_check_runs_its_command() -> None:
    names = FrozenList(("proto", "client", "home", "app"))
    loaded = load_command_checks(CHECKS_TEXT, language="rust", packages=names)
    assert not loaded.problems
    assert FrozenList(
        (
            command_check.name,
            "\t".join(command_checks.argv(command_check, pins=PINS)),
        )
        for command_check in loaded.entries
    ) == (
        ("scrub", "tools/scrub.py\t--check"),
        ("wasm", "tools/wasm.sh"),
        ("browser", "tools/e2e.sh"),
    )
    assert (
        FrozenList(
            package.name for package in workspace(read_metadata(METADATA))
        )
        == names
    )


def test_unchanged_inputs_give_the_same_distinct_keys() -> None:
    keys = keyed()
    assert keyed() == keys
    assert len(FrozenOrderedSet(keys.values())) == len(keys)
    assert all(len(key) == 40 for key in keys.values())
    assert all(
        character in "0123456789abcdef"
        for character in keys.get("lint app", "")
    )


def test_changing_a_crate_reruns_it_and_its_dependents() -> None:
    assert rerun("crates/client/src/lib.rs") == (
        "exceptions .",
        "format .",
        "lint client",
        "lint app",
        "test client",
        "test app",
        "command wasm",
        "command browser",
    )
    assert rerun("crates/client/README.md") == rerun("crates/client/src/lib.rs")


def test_changing_a_leaf_crate_reruns_only_it() -> None:
    assert rerun("crates/home/src/lib.rs") == (
        "exceptions .",
        "format .",
        "lint home",
        "test home",
    )


def test_docs_outside_packages_rerun_only_project_checks() -> None:
    assert rerun("README.md", "docs/design.md") == ("exceptions .", "format .")


def test_files_outside_every_package_rerun_every_package() -> None:
    assert rerun("rust-toolchain.toml") == (
        *PROJECT_CHECKS,
        *PACKAGE_CHECKS,
        "command wasm",
        "command browser",
    )
    assert rerun("Cargo.toml") == rerun("rust-toolchain.toml")
    assert rerun("Cargo.lock") == rerun("rust-toolchain.toml")


@pytest.mark.parametrize(
    "path",
    FrozenList((
        "web/package.json",
        "web/tsconfig.json",
        "web/src/app.ts",
        "web/public/icon.png",
    )),
)
def test_a_command_check_owned_typescript_edit_leaves_rust_check_keys_unchanged(
    path: str,
) -> None:
    projects = ("exceptions", "format")
    before = keyed(
        FrozenOrderedDict({**FILES, "CLAUDE.md": "doc"}), projects=projects
    )
    after = keyed(
        FrozenOrderedDict({**edited(path), "CLAUDE.md": "doc"}),
        projects=projects,
    )
    assert changed_keys(before, after=after) == (
        "exceptions .",
        "command browser",
    )


@pytest.mark.parametrize(
    "path",
    FrozenList((
        "crates/app/web/data.json",
        "fixtures/replay.json",
        "web/src/interop.rs",
        "web/rustfmt.toml",
        "web/Cargo.toml",
        "web/rust-target.inc",
    )),
)
def test_rust_project_keys_keep_rust_and_shared_inputs(path: str) -> None:
    projects = ("format",)
    before = keyed(projects=projects)
    after = keyed(
        FrozenOrderedDict({**FILES, path: "changed"}), projects=projects
    )
    assert FrozenOrderedSet(("format .",)) <= FrozenOrderedSet(
        changed_keys(before, after=after)
    )


def test_rust_project_keys_keep_workspace_inputs_when_metadata_is_missing() -> (
    None
):
    projects = ("format",)
    given = Given(metadata="{}")
    before = keyed(given=given, projects=projects)
    after = keyed(edited("web/src/app.ts"), given=given, projects=projects)
    assert changed_keys(before, after=after) == ("format .",)


def test_cargo_package_ownership_takes_precedence_over_command_check_ownership() -> (
    None
):
    assert rerun("crates/app/web/data.json") == (
        *PROJECT_CHECKS,
        "lint app",
        "test app",
        "command browser",
    )


def test_a_shared_fixture_remains_a_rust_input_even_when_a_command_check_reads_it() -> (
    None
):
    assert rerun("fixtures/replay.json") == (
        *PROJECT_CHECKS,
        *PACKAGE_CHECKS,
        "command wasm",
        "command browser",
    )


def test_a_fixture_in_a_crate_reruns_only_that_crate() -> None:
    assert rerun("crates/home/src/flow/test-flow.toml") == (
        *PROJECT_CHECKS,
        "lint home",
        "test home",
    )


def test_a_fixture_in_a_dependency_reruns_its_dependents_which_may_read_it() -> (
    None
):
    assert rerun("crates/client/tests/data.json") == rerun(
        "crates/client/src/lib.rs"
    )


def test_a_command_check_with_paths_reads_only_those_paths() -> None:
    assert "command scrub" in rerun("tools/scrub.py")
    assert "command scrub" not in rerun("Cargo.lock")


def test_a_manifest_reruns_its_crate_and_its_dependents() -> None:
    assert rerun("crates/client/Cargo.toml") == rerun(
        "crates/client/src/lib.rs"
    )


def test_the_toolchain_and_the_standards_are_in_every_key() -> None:
    keys = keyed()
    newer = keyed(given=Given(toolchain="cargo 1.96.0-nightly"))
    assert changed_keys(keys, after=newer) == FrozenList(keys)
    changed = keyed(given=Given(standards="other"))
    assert changed_keys(keys, after=changed) == FrozenList(keys)


def test_keys_hash_the_language_check_scope_and_inputs() -> None:
    context = Context(
        language="rust",
        standards="tree",
        toolchain="cargo 1.95.0-nightly",
        tools=FrozenOrderedDict({"lint": "clippy 0.1.95"}),
    )
    files = FrozenList(
        File(path=path, blob=f"100644 {blob:0<40}")
        for path, blob in FILES.items()
    )
    whole = fingerprint(files)
    scoped = package_inputs(
        files,
        packages=workspace(read_metadata(METADATA)),
        command_check_owned=(
            "web/package.json",
            "web/tsconfig.json",
            "web/src/app.ts",
            "web/public/icon.png",
        ),
    )
    keys = keyed()
    assert keys.get("lint app", "") == key(
        context, check="lint", scope="app", inputs=scoped.get("app", "")
    )
    assert keys.get("exceptions .") == key(
        context, check="exceptions", scope=".", inputs=whole
    )
    assert keys.get("format .") != key(
        Context(
            language="python",
            standards="tree",
            toolchain="cargo 1.95.0-nightly",
        ),
        check="format",
        scope=".",
        inputs=whole,
    )
    assert key(context, check="lint", scope=".", inputs=whole) != key(
        context, check="lint", scope="app", inputs=whole
    )
    scrub = fingerprint(
        FrozenList(file for file in files if file.path == "tools/scrub.py")
    )
    assert keys.get("command scrub") == key(
        context,
        check="command tools/scrub.py --check",
        scope="scrub",
        inputs=digest((digest((scrub,)), fingerprint(()))),
    )
    assert len(FrozenOrderedSet(keys.values())) == len(keys)


def test_a_tool_s_version_is_in_its_check_s_keys_only() -> None:
    changed = changed_keys(keyed(), after=keyed(lint="clippy 0.1.96"))
    assert changed == FrozenList(
        check for check in PACKAGE_CHECKS if "lint" in check
    )


def test_changing_a_browser_scenario_reruns_the_browser_command_check() -> None:
    scenario = "crates/app/tests-e2e/scenarios/hosts.ts"
    assert "command browser" in rerun(scenario)
    for read in ("tools/e2e.sh", "crates/proto/src/lib.rs", "Cargo.lock"):
        assert "command browser" in rerun(read)
    assert "command browser" not in rerun("crates/home/src/lib.rs")
    assert "command browser" not in rerun("README.md")


def command_check_keys(pins: Pins) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(
        (check.removeprefix("command "), check_key)
        for check, check_key in keyed(given=Given(pins=pins)).items()
        if check.startswith("command ")
    )


def test_a_command_check_s_key_holds_the_pins_of_its_tools() -> None:
    before = command_check_keys(PINS)
    after = command_check_keys(pinned(FrozenOrderedDict({"NODE": "26.14.0"})))
    assert changed_keys(before, after=after) == ("browser",)
    assert (
        command_check_keys(pinned(FrozenOrderedDict({"DX": "0.8.0"}))) == before
    )


def test_workspace_files_share_the_paths_of_named_unused_exceptions() -> None:
    metadata = read_metadata(METADATA)
    packages = workspace(metadata)
    exceptions = load(
        entry("crates/proto/src/lib.rs", rule="unused")
        + 'names = ["f"]\n'
        + entry("crates/home/src/lib.rs", rule="unused")
    )
    found = workspace_files(
        files_of(FILES),
        metadata=metadata,
        packages=packages,
        loaded=load_command_checks(
            None, language="rust", packages=FrozenList(p.name for p in packages)
        ),
        exceptions=exceptions,
    )
    assert found.shared == ("crates/proto/src/lib.rs",)
