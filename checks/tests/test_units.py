import json
from dataclasses import dataclass, replace
from functools import partial
lazy from collections.abc import Mapping, Sequence

import pytest
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet
from standards_rust.gates.rust import (
    ProjectFiles,
    package_inputs,
    read_metadata,
    workspace_files,
)
from standards_rust.rules.cargo import workspace
from standards_testkit.helpers import (
    exception_document,
    load,
    load_suites,
    tsconfig,
)
from standards_typescript.gates.typescript import (
    source_candidate,
    workspace_format,
)

from checks.base.git_index import Entry, File, Snapshot, parse_record
from checks.base.values import required
from checks.plan import suites, units
from checks.plan.declaration import Command, Sources, Unit
from checks.plan.keys import Facts, keys
from checks.plan.units import (
    Context,
    digest,
    fingerprint,
    key,
    pins_of,
    project_inputs,
)
from tests.texts import manifests
lazy from checks.base.sides import Language, Side
lazy from checks.plan import declaration
lazy from checks.plan.results import Tier

ROOT = "/work"
FILES = FrozenOrderedDict({
    "Cargo.toml": "a1",
    "Cargo.lock": "a2",
    "README.md": "a3",
    "docs/design.md": "a4",
    "tools/scrub.py": "a5",
    "rust-toolchain.toml": "a6",
    "crates/proto/Cargo.toml": "b1",
    "crates/proto/src/lib.rs": "b2",
    "crates/client/Cargo.toml": "c0",
    "crates/client/src/lib.rs": "c1",
    "crates/client/README.md": "c2",
    "crates/client/tests/data.json": "c3",
    "crates/home/Cargo.toml": "d0",
    "crates/home/src/lib.rs": "d1",
    "crates/home/src/flow/test-flow.toml": "d2",
    "crates/app/Cargo.toml": "e0",
    "crates/app/src/main.rs": "e1",
    "crates/app/tests-e2e/scenarios/hosts.ts": "e2",
    "tools/e2e.sh": "a7",
    "web/package.json": "f1",
    "web/tsconfig.json": "f2",
    "web/src/app.ts": "f3",
    "web/public/icon.png": "f4",
    "fixtures/replay.json": "f5",
    "crates/app/web/data.json": "f6",
    "web/rust-target.inc": "f7",
})
PINS = "# The versions.\nNODE=26.13.1\nDX=0.7.10\nnot a pin\n"
SUITES = """
[[suite]]
name = "scrub"
command = ["tools/scrub.py", "--check"]
[[suite.when]]
tier = "commit"
paths = ["tools/scrub.py", "docs/**/*.txt"]

[[suite]]
name = "wasm"
command = ["tools/wasm.sh"]
[[suite.when]]
tier = "commit"
packages = ["client"]

[[suite]]
name = "browser"
command = ["tools/e2e.sh"]
tools = ["NODE"]
owns = ["web/**", "crates/app/web/**"]
[[suite.when]]
tier = "step"
packages = ["app"]
paths = ["tools/e2e.sh", "fixtures/**"]
[[suite.when]]
tier = "release"
"""
PACKAGE_UNITS = FrozenList(
    f"{check} {name}"
    for check in ("lint", "test")
    for name in ("proto", "client", "home", "app")
)
TRUE = Command(FrozenList(("true",)))
SUITE_SCOPED = FrozenOrderedSet(("format", "shell-share"))
TSCONFIG = (
    '{"files":["app.ts"],"compilerOptions":{"types":[],"noResolve":true,'
    '"module":"esnext","libReplacement":false}}'
)


def member(
    name: str, *dependencies: str, source: str = ""
) -> Mapping[str, object]:
    return {
        "name": name,
        "manifest_path": f"{ROOT}/crates/{name}/Cargo.toml",
        "targets": [{"src_path": f"{ROOT}/{source}", "kind": ["bin"]}]
        if source
        else [],
        "dependencies": [
            {"name": "serde", "path": None},
            *(
                {"name": dependency, "path": f"{ROOT}/crates/{dependency}"}
                for dependency in dependencies
            ),
        ],
    }


METADATA = json.dumps({
    "workspace_root": ROOT,
    "packages": [
        member("proto"),
        member("client", "proto"),
        member("home"),
        member("app", "client", source="web/rust-target.inc"),
    ],
})


def snapshot(files: Mapping[str, str]) -> Snapshot:
    entries = FrozenList(
        Entry(
            path, "120000" if path == "CLAUDE.md" else "100644", f"{blob:0<40}"
        )
        for path, blob in files.items()
    )
    return Snapshot(ROOT, "", "tree", entries, entries, FrozenList())


def files_of(files: Mapping[str, str]) -> FrozenList[File]:
    return FrozenList(
        File(entry.path, f"{entry.mode} {entry.blob}")
        for entry in snapshot(files).worktree
    )


def scoped(found: ProjectFiles, _: declaration.Context) -> str | None:
    return project_inputs(found.rust_inputs, None, found.shared)


@dataclass(frozen=True, slots=True)
class Given:
    language: Language = "rust"
    tier: Tier = "commit"
    standards: str = "tree"
    toolchain: str = "cargo 1.95.0-nightly"
    generated: str = ""
    exceptions: str | None = None
    config: str = ""
    pins: str = PINS
    suites: str = SUITES
    metadata: str = METADATA


def labelled(
    files: Mapping[str, str], declared: Sequence[Unit], given: Given
) -> FrozenOrderedDict[str, str]:
    pins = pins_of(given.pins)
    metadata = read_metadata(given.metadata)
    packages = workspace(metadata)
    loaded = load_suites(
        given.suites,
        given.language,
        FrozenList(package.name for package in packages),
        FrozenList(pins),
    )
    found = workspace_files(
        files_of(files), metadata, packages, loaded, load(given.exceptions)
    )
    facts = Facts(
        given.language,
        given.tier,
        given.standards,
        given.toolchain,
        given.generated,
        FrozenOrderedDict(found.packages),
        exception_document(given.exceptions),
    )
    context = declaration.Context(
        ROOT, "/standards", pins, snapshot(files), "/logs"
    )
    taken = keys(facts, context, declared, loaded)
    assert not taken.errors
    return FrozenOrderedDict(
        (f"{check} {scope}", unit_key)
        for (check, scope), unit_key in taken.keys.items()
    )


def rust_units(
    files: Mapping[str, str], given: Given, projects: Sequence[str]
) -> FrozenList[Unit]:
    metadata = read_metadata(given.metadata)
    packages = workspace(metadata)
    found = workspace_files(
        files_of(files),
        metadata,
        packages,
        load_suites(
            given.suites,
            "rust",
            FrozenList(package.name for package in packages),
            FrozenList(pins_of(given.pins)),
        ),
        load(None),
    )
    return FrozenList((
        *(
            Unit(
                check,
                "commit",
                "project",
                TRUE,
                inputs=partial(scoped, found)
                if check in SUITE_SCOPED
                else None,
            )
            for check in projects
        ),
        Unit("lint", "commit", "packages", TRUE, tools=FrozenList(("LINT",))),
        Unit(
            "test", "commit", "packages", TRUE, tools=FrozenList(("NEXTEST",))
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
    tools = f"LINT={lint}\nNEXTEST=cargo-nextest 0.9.100\n"
    pinned = replace(chosen, pins=f"{chosen.pins}{tools}")
    return labelled(files, rust_units(files, pinned, projects), pinned)


def edited(*paths: str) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(
        (path, "f" if path in paths else blob) for path, blob in FILES.items()
    )


def changed_keys(
    before: Mapping[str, str], after: Mapping[str, str]
) -> FrozenList[str]:
    return FrozenList(
        unit for unit in before if before.get(unit) != after.get(unit)
    )


def rerun(*paths: str, tier: Tier = "commit") -> FrozenList[str]:
    given = Given(tier=tier)
    return changed_keys(keyed(given=given), keyed(edited(*paths), given=given))


PROJECT_UNITS = ("exceptions .", "format .")


def test_each_check_is_a_unit_of_the_project_or_of_each_package() -> None:
    assert tuple(keyed()) == (
        "exceptions .",
        "format .",
        *PACKAGE_UNITS,
        "suite scrub",
        "suite wasm",
    )


def test_a_tier_runs_the_suites_its_triggers_name() -> None:
    names = FrozenList(("proto", "client", "home", "app"))
    pins = pins_of(PINS)
    loaded = load_suites(SUITES, "rust", names, FrozenList(pins))
    assert not loaded.problems
    assert FrozenList(
        (suite.name, "\t".join(suites.argv(suite, pins)))
        for suite in loaded.entries
        if suites.active(suite, "step")
    ) == (
        ("scrub", "tools/scrub.py\t--check"),
        ("wasm", "tools/wasm.sh"),
        ("browser", "tools/e2e.sh"),
    )
    assert (
        tuple(package.name for package in workspace(read_metadata(METADATA)))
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
        "suite wasm",
    )
    assert rerun("crates/client/README.md") == rerun("crates/client/src/lib.rs")


def test_changing_a_leaf_crate_reruns_only_it() -> None:
    assert rerun("crates/home/src/lib.rs") == (
        "exceptions .",
        "format .",
        "lint home",
        "test home",
    )


def test_docs_outside_packages_rerun_only_project_units() -> None:
    assert rerun("README.md", "docs/design.md") == ("exceptions .", "format .")


def test_files_outside_every_package_rerun_every_package() -> None:
    assert rerun("rust-toolchain.toml") == (
        *PROJECT_UNITS,
        *PACKAGE_UNITS,
        "suite wasm",
    )
    assert rerun("Cargo.toml") == rerun("rust-toolchain.toml")
    assert rerun("Cargo.lock") == rerun("rust-toolchain.toml")


@pytest.mark.parametrize(
    "path",
    [
        "web/package.json",
        "web/tsconfig.json",
        "web/src/app.ts",
        "web/public/icon.png",
    ],
)
def test_a_suite_owned_typescript_edit_leaves_rust_check_keys_unchanged(
    path: str,
) -> None:
    projects = ("exceptions", "format", "shell-share")
    given = Given(tier="step")
    before = keyed(
        {**FILES, "CLAUDE.md": "doc"}, given=given, projects=projects
    )
    after = keyed(
        {**edited(path), "CLAUDE.md": "doc"}, given=given, projects=projects
    )
    assert changed_keys(before, after) == ("exceptions .", "suite browser")


@pytest.mark.parametrize(
    "path",
    [
        "crates/app/web/data.json",
        "fixtures/replay.json",
        "web/src/interop.rs",
        "web/rustfmt.toml",
        "web/Cargo.toml",
        "web/rust-target.inc",
    ],
)
def test_rust_project_keys_keep_rust_and_shared_inputs(path: str) -> None:
    projects = ("format", "shell-share")
    before = keyed(projects=projects)
    after = keyed({**FILES, path: "changed"}, projects=projects)
    assert FrozenOrderedSet(("format .", "shell-share .")) <= FrozenOrderedSet(
        changed_keys(before, after)
    )


def test_rust_project_keys_keep_workspace_inputs_when_metadata_is_missing() -> (
    None
):
    projects = ("format", "shell-share")
    given = Given(metadata="{}")
    before = keyed(given=given, projects=projects)
    after = keyed(edited("web/src/app.ts"), given=given, projects=projects)
    assert changed_keys(before, after) == ("format .", "shell-share .")


def test_cargo_package_ownership_takes_precedence_over_suite_ownership() -> (
    None
):
    assert rerun("crates/app/web/data.json", tier="step") == (
        *PROJECT_UNITS,
        "lint app",
        "test app",
        "suite browser",
    )


def test_a_shared_fixture_remains_a_rust_input_even_when_a_suite_reads_it() -> (
    None
):
    assert rerun("fixtures/replay.json", tier="step") == (
        *PROJECT_UNITS,
        *PACKAGE_UNITS,
        "suite wasm",
        "suite browser",
    )


def test_a_fixture_in_a_crate_reruns_only_that_crate() -> None:
    assert rerun("crates/home/src/flow/test-flow.toml") == (
        *PROJECT_UNITS,
        "lint home",
        "test home",
    )


def test_a_fixture_in_a_dependency_reruns_its_dependents_which_may_read_it() -> (
    None
):
    assert rerun("crates/client/tests/data.json") == rerun(
        "crates/client/src/lib.rs"
    )


def test_a_suite_with_paths_reads_only_those_paths() -> None:
    assert "suite scrub" in rerun("tools/scrub.py")
    assert "suite scrub" not in rerun("Cargo.lock")


def test_a_manifest_reruns_its_crate_and_its_dependents() -> None:
    assert rerun("crates/client/Cargo.toml") == rerun(
        "crates/client/src/lib.rs"
    )


def test_a_suite_follows_its_triggers_at_the_tier() -> None:
    assert "suite browser" in rerun("crates/app/src/main.rs", tier="step")
    assert "suite browser" not in rerun("crates/home/src/lib.rs", tier="step")
    assert "suite browser" in rerun("crates/home/src/lib.rs", tier="release")
    assert "suite browser" in rerun("README.md", tier="release")


def test_the_toolchain_and_the_standards_are_in_every_key() -> None:
    keys = keyed()
    newer = keyed(given=Given(toolchain="cargo 1.96.0-nightly"))
    assert changed_keys(keys, newer) == tuple(keys)
    changed = keyed(given=Given(standards="other"))
    assert changed_keys(keys, changed) == tuple(keys)


def test_a_key_does_not_depend_on_the_tier() -> None:
    commit, step = keyed(), keyed(given=Given(tier="step"))
    assert all(step.get(unit) == key for unit, key in commit.items())


def test_suite_problems_are_reported() -> None:
    loaded = load_suites("[other]\n", "rust", FrozenList(), FrozenList())
    assert loaded.problems == (
        "checks.toml: unknown table `other`; fix: remove it, or make it a [[suite]]",
    )


def test_a_project_without_packages_has_only_project_units() -> None:
    declared = (
        Unit("lint", "commit", "project", TRUE),
        Unit("test", "commit", "packages", TRUE),
    )
    given = Given("python", "step", "s", "uv", metadata="{}", suites="")
    assert tuple(labelled(FILES, declared, given)) == ("lint .",)


def test_keys_hash_the_language_check_scope_and_inputs() -> None:
    context = Context(
        "rust",
        "tree",
        "cargo 1.95.0-nightly",
        FrozenOrderedDict({"lint": "clippy 0.1.95"}),
    )
    files = FrozenList(
        File(path, f"100644 {blob:0<40}") for path, blob in FILES.items()
    )
    whole = fingerprint(files)
    scoped = package_inputs(
        files,
        workspace(read_metadata(METADATA)),
        (
            "web/package.json",
            "web/tsconfig.json",
            "web/src/app.ts",
            "web/public/icon.png",
        ),
    )
    keys = keyed()
    assert keys.get("lint app", "") == key(
        context, "lint", "app", scoped.get("app", "")
    )
    assert keys.get("exceptions .") == key(context, "exceptions", ".", whole)
    assert keys.get("format .") != key(
        Context("python", "tree", "cargo 1.95.0-nightly"), "format", ".", whole
    )
    assert key(context, "lint", ".", whole) != key(
        context, "lint", "app", whole
    )
    scrub = fingerprint(
        FrozenList(file for file in files if file.path == "tools/scrub.py")
    )
    assert keys.get("suite scrub") == key(
        context,
        "suite tools/scrub.py --check",
        "scrub",
        digest((digest((scrub,)), fingerprint(()))),
    )
    assert len(FrozenOrderedSet(keys.values())) == len(keys)


def test_a_generated_input_changes_every_typescript_key() -> None:
    declared = (
        Unit("lint", "commit", "project", TRUE, paths=FrozenList(("*.ts",))),
        Unit("test", "commit", "project", TRUE),
    )

    def generated(input_key: str) -> FrozenOrderedDict[str, str]:
        given = Given(
            "typescript", "step", generated=input_key, metadata="{}", suites=""
        )
        return labelled({}, declared, given)

    direct, first, second = map(generated, ("", "first", "second"))
    assert changed_keys(direct, first) == ("lint .", "test .")
    assert changed_keys(first, second) == ("lint .", "test .")


def test_a_record_s_path_may_hold_a_tab() -> None:
    assert parse_record("100644 abc 0\ta\tb") == File("a\tb", "100644 abc")


@pytest.mark.parametrize("record", ["100644 abc 0", "100644 abc 0\t"])
def test_a_record_requires_a_path(record: str) -> None:
    with pytest.raises(ValueError, match=r"^Git index record has no path$"):
        _ = parse_record(record)


def test_a_tool_s_version_is_in_its_check_s_keys_only() -> None:
    changed = changed_keys(keyed(), keyed(lint="clippy 0.1.96"))
    assert changed == tuple(unit for unit in PACKAGE_UNITS if "lint" in unit)


def test_changing_a_browser_scenario_reruns_the_browser_suite() -> None:
    scenario = "crates/app/tests-e2e/scenarios/hosts.ts"
    assert "suite browser" in rerun(scenario, tier="step")
    for read in ("tools/e2e.sh", "crates/proto/src/lib.rs", "Cargo.lock"):
        assert "suite browser" in rerun(read, tier="step")
    assert "suite browser" not in rerun("crates/home/src/lib.rs", tier="step")
    assert "suite browser" not in rerun("README.md", tier="step")


def suite_keys(pins: str) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(
        (unit.removeprefix("suite "), unit_key)
        for unit, unit_key in keyed(given=Given(tier="step", pins=pins)).items()
        if unit.startswith("suite ")
    )


def test_a_suite_s_key_holds_the_pins_of_its_tools() -> None:
    before = suite_keys(PINS)
    after = suite_keys(PINS.replace("26.13.1", "26.14.0"))
    assert changed_keys(before, after) == ("browser",)
    assert suite_keys(PINS.replace("DX=0.7.10", "DX=0.8.0")) == before


def test_a_suite_naming_an_unpinned_tool_is_a_problem() -> None:
    loaded = load_suites(
        SUITES, "rust", FrozenList(("app",)), FrozenList(("DX",))
    )
    assert (
        "checks.toml: suite 3 names no pinned tool `NODE`; fix: pin `NODE` in tools.env, or remove it from `tools`"
    ) in loaded.problems


PYTHON_FILES = FrozenOrderedDict({
    "pyproject.toml": "a1",
    "exceptions.toml": "a2",
    "uv.lock": "a3",
    "pkg/core.py": "b1",
    "pkg/test_core.py": "b2",
    "tests/test_core.py": "c1",
    "conftest.py": "c2",
})


def side_unit(check: str, side: Side | None = None) -> Unit:
    return Unit(check, "commit", "project", TRUE, side=side)


PYTHON_UNITS = (
    side_unit("lint"),
    side_unit("unused", "sources"),
    side_unit("unused-tests", "tests"),
)


def project_keys(
    files: Mapping[str, str], declared: Sequence[Unit], exceptions: str = ""
) -> FrozenOrderedDict[str, str]:
    chosen = Given("python", exceptions=exceptions, metadata="{}", suites="")
    return FrozenOrderedDict(
        (check, unit_key)
        for unit, unit_key in labelled(files, declared, chosen).items()
        for check, _, _ in (unit.partition(" "),)
    )


def python_keys(
    *edits: str, exceptions: str = ""
) -> FrozenOrderedDict[str, str]:
    files = FrozenOrderedDict(
        (path, "f" if path in edits else blob)
        for path, blob in PYTHON_FILES.items()
    )
    return project_keys(files, PYTHON_UNITS, exceptions)


def python_rerun(*paths: str) -> FrozenList[str]:
    return changed_keys(python_keys(), python_keys(*paths))


def test_a_source_file_reruns_the_sources_side_only() -> None:
    assert python_rerun("pkg/core.py") == ("lint", "unused")


def test_a_test_file_reruns_the_tests_side_only() -> None:
    for path in ("tests/test_core.py", "pkg/test_core.py", "conftest.py"):
        assert python_rerun(path) == ("lint", "unused-tests"), path


def test_the_config_reruns_both_sides() -> None:
    for path in ("pyproject.toml", "exceptions.toml"):
        assert python_rerun(path) == ("lint", "unused", "unused-tests"), path


MODULE_FILES = FrozenOrderedDict({
    **PYTHON_FILES,
    "pkg/shell.py": "b3",
    "README.md": "d1",
    "docs/notes.txt": "d2",
    "web/app.ts": "d3",
})


MODULES = ("pkg/core.py", "pkg/shell.py")


def module_unit(check: str, modules: Sequence[str] = MODULES) -> Unit:
    return Unit(check, "release", "modules", TRUE, packages=FrozenList(modules))


MUTATION = module_unit("mutation")


def module_keys(
    *edits: str, declared: Sequence[Unit] = (MUTATION,)
) -> FrozenOrderedDict[str, str]:
    files = FrozenOrderedDict(
        (path, "f" if path in edits else blob)
        for path, blob in MODULE_FILES.items()
    )
    chosen = Given("python", metadata="{}", suites="")
    return labelled(files, declared, chosen)


def module_rerun(*paths: str) -> FrozenList[str]:
    return FrozenList(
        scope
        for unit in changed_keys(module_keys(), module_keys(*paths))
        for _, _, scope in (unit.partition(" "),)
    )


def test_each_declared_module_is_a_scope() -> None:
    assert FrozenList(module_keys()) == (
        "mutation pkg/core.py",
        "mutation pkg/shell.py",
    )


def test_modules_with_the_same_content_have_distinct_keys() -> None:
    core, shell = module_keys("pkg/core.py", "pkg/shell.py").values()
    assert core != shell


def test_two_checks_of_one_module_have_distinct_keys() -> None:
    found = module_keys(declared=(module_unit("mutation"), module_unit("fuzz")))
    assert FrozenList(found) == (
        "mutation pkg/core.py",
        "mutation pkg/shell.py",
        "fuzz pkg/core.py",
        "fuzz pkg/shell.py",
    )
    assert len(FrozenOrderedSet(found.values())) == len(found)


def test_a_source_file_reruns_its_module_only() -> None:
    assert module_rerun("pkg/core.py") == ("pkg/core.py",)
    assert module_rerun("pkg/shell.py") == ("pkg/shell.py",)


def test_a_test_or_a_config_reruns_every_module() -> None:
    for path in ("tests/test_core.py", "conftest.py", "pyproject.toml"):
        assert module_rerun(path) == MODULES, path
    assert module_rerun("web/app.ts") == MODULES


def core_tests(
    context: declaration.Context,
) -> FrozenOrderedDict[str, FrozenList[str]]:
    reached = ("pkg/core.py",) if context.project == ROOT else ()
    return FrozenOrderedDict({"tests/test_core.py": FrozenList(reached)})


def no_reach(_: object) -> None:
    return None


def test_a_mapped_test_reruns_only_the_modules_it_reaches() -> None:
    reaching = (replace(MUTATION, reached=core_tests),)
    before = module_keys(declared=reaching)
    after = module_keys("tests/test_core.py", declared=reaching)
    assert changed_keys(before, after) == ("mutation pkg/core.py",)


def test_an_unmapped_test_still_reruns_every_module() -> None:
    reaching = (replace(MUTATION, reached=core_tests),)
    for path in ("conftest.py", "pkg/test_core.py", "pyproject.toml"):
        before = module_keys(declared=reaching)
        after = module_keys(path, declared=reaching)
        assert len(changed_keys(before, after)) == len(MODULES), path


def test_an_unknown_reach_keys_every_test_into_every_module() -> None:
    unknown = (replace(MUTATION, reached=no_reach),)
    assert module_keys(declared=unknown) == module_keys(declared=(MUTATION,))


def test_a_file_no_check_reads_reruns_no_module() -> None:
    assert module_rerun("README.md", "docs/notes.txt") == ()


def test_a_named_unused_exception_keys_its_files_on_both_sides() -> None:
    exceptions = (
        '[[exception]]\npath = "pkg/*.py"\nrule = "unused"\nreason = "r"\n'
        'names = ["f"]\n'
    )
    for path in ("pkg/core.py", "pkg/test_core.py"):
        before = python_keys(exceptions=exceptions)
        after = python_keys(path, exceptions=exceptions)
        assert changed_keys(before, after) == ("lint", "unused", "unused-tests")
    before = python_keys(exceptions=exceptions)
    after = python_keys("tests/test_core.py", exceptions=exceptions)
    assert changed_keys(before, after) == ("lint", "unused-tests")


WORKFLOW_FILES = FrozenOrderedDict({
    **PYTHON_FILES,
    ".github/workflows/ci.yml": "d1",
    ".github/actions/setup/action.yml": "d2",
})


def workflow_keys(*edits: str) -> FrozenOrderedDict[str, str]:
    files = FrozenOrderedDict(
        (path, "f" if path in edits else blob)
        for path, blob in WORKFLOW_FILES.items()
    )
    workflows = Unit(
        "workflows",
        "commit",
        "project",
        TRUE,
        paths=FrozenList((".github/**", "exceptions.toml")),
    )
    return project_keys(files, (side_unit("lint"), workflows))


def test_a_check_with_paths_reruns_only_on_those_files() -> None:
    for path in (
        ".github/workflows/ci.yml",
        ".github/actions/setup/action.yml",
        "exceptions.toml",
    ):
        assert changed_keys(workflow_keys(), workflow_keys(path)) == (
            "lint",
            "workflows",
        ), path
    assert changed_keys(workflow_keys(), workflow_keys("pkg/core.py")) == (
        "lint",
    )


def test_a_check_without_a_side_reruns_on_any_file() -> None:
    assert all("lint" in python_rerun(path) for path in PYTHON_FILES)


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
        "package.json": json.dumps({"workspaces": patterns}),
        "packages/core/package.json": '{"name":"core"}',
        path: manifest,
    })
    files = files_of(FrozenOrderedDict((file, "a1") for file in texts))
    formatting = workspace_format(files, manifests(texts))
    workspace = FrozenOrderedSet((".",))
    assert FrozenOrderedSet(formatting.scopes) <= workspace
    assert FrozenOrderedSet(formatting.owners.values()) <= workspace


def measurement_keys(
    files: Mapping[str, str], *, generated: str = ""
) -> FrozenOrderedDict[str, str]:
    candidate = source_candidate(files_of(files), tsconfig(TSCONFIG))
    api = Unit(
        "api",
        "commit",
        "project",
        TRUE,
        sources=Sources("", bool, bool, lambda _: candidate),
    )
    given = Given("typescript", generated=generated, metadata="{}", suites="")
    return FrozenOrderedDict(
        (scope, unit_key)
        for unit, unit_key in labelled(files, (api,), given).items()
        for _, _, scope in (unit.partition(" "),)
    )


def test_an_isolated_test_edit_only_changes_the_full_measurement_key() -> None:
    files = {"app.ts": "a1", "app.spec.ts": "a2", "tsconfig.json": "a3"}
    before = measurement_keys(files)
    after = measurement_keys({**files, "app.spec.ts": "b2"})
    assert required(before, ".") != required(after, ".")
    assert required(before, "@sources") == required(after, "@sources")


def test_measurement_source_keys_include_test_paths_and_other_inputs() -> None:
    files = {"app.ts": "a1", "app.spec.ts": "a2", "tsconfig.json": "a3"}
    before = required(measurement_keys(files), "@sources")
    after = (
        measurement_keys({**files, "another.spec.ts": "a4"}),
        measurement_keys({**files, "app.ts": "b1"}),
        measurement_keys({**files, "tsconfig.json": "b3"}),
        measurement_keys(files, generated="new generated output"),
    )
    assert all(required(keys, "@sources") != before for keys in after)


def test_mixed_unused_glob_keys_the_other_side_for_its_owner() -> None:
    exceptions = (
        '[[exception]]\npath = "pkg/*.py"\nrule = "unused"\nreason = "r"\n'
    )
    before = python_keys(exceptions=exceptions)
    after = python_keys("tests/test_core.py", exceptions=exceptions)
    assert changed_keys(before, after) == ("lint", "unused", "unused-tests")


def test_a_key_hashes_its_fields_and_only_a_given_input_key() -> None:
    plain = Context("rust", "tree", "cargo")
    fields = ("rust", "lint", ".", "tree", "cargo", "in")
    assert key(plain, "lint", ".", "in") == digest(fields)[:40]
    generated = replace(plain, input_key="gen")
    assert key(generated, "lint", ".", "in") == digest((*fields, "gen"))[:40]


def test_a_file_no_package_owns_is_common_to_every_package() -> None:
    library = File("a/lib.rs", "100644 b")
    files = FrozenList((File("Cargo.toml", "100644 a"), library))
    edges = FrozenOrderedDict({"a": FrozenList[str]()})
    owners = FrozenOrderedDict({"a/lib.rs": "a"})
    assert units.package_inputs(files, owners, edges, ()) == (
        units.package_inputs(files, {**owners, "Cargo.toml": ""}, edges, ())
    )
    assert units.package_inputs(files, owners, edges, ()) != (
        units.package_inputs((library,), owners, edges, ())
    )
