import json
lazy from collections.abc import Mapping, Sequence

import pytest
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.core.cargo import workspace
from checks.core.git_index import File, parse_record
from checks.core.shell_data import UnitRecord
from checks.core.units import (
    Context,
    digest,
    fingerprint,
    key,
    package_inputs,
    request,
)
from checks.core.units import run as execute
from checks.core.values import Inputs, Outcome, Request, required
from tests.helpers import metadata_of, parsed_json, ran, reads


def run(arguments: Sequence[str], given: Inputs) -> Outcome:
    return ran(request, execute, arguments, given)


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
command = "tools/scrub.py --check"
[[suite.when]]
tier = "commit"
paths = ["tools/scrub.py", "docs/**/*.txt"]

[[suite]]
name = "wasm"
command = "tools/wasm.sh"
[[suite.when]]
tier = "commit"
packages = ["client"]

[[suite]]
name = "browser"
command = "tools/e2e.sh"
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


def listing(files: Mapping[str, str]) -> str:
    return "".join(
        f"{'120000' if path == 'CLAUDE.md' else '100644'} {blob:0<40} 0\t{path}\0"
        for path, blob in files.items()
    )


def outcome(
    files: Mapping[str, str] = FILES,
    *,
    tier: str = "commit",
    suites: str = SUITES,
    pins: str = PINS,
    **versions: str,
) -> Outcome:
    toolchain = versions.get("toolchain", "cargo 1.95.0-nightly")
    standards = versions.get("standards", "tree")
    lint = versions.get("lint", "clippy 0.1.95")
    projects = versions.get("projects", "exceptions,format")
    texts = FrozenOrderedDict({
        "listing": listing(files),
        "checks.toml": suites,
        "m.json": versions.get("metadata", METADATA),
        "tools.env": pins,
    })
    arguments = (
        "rust",
        tier,
        "listing",
        "--metadata=m.json",
        "--pins=tools.env",
        f"--standards={standards}",
        f"--toolchain={toolchain}",
        f"--project={projects}",
        "--package=lint,test",
        f"--tool=lint={lint}",
        "--tool=test=cargo-nextest 0.9.100",
    )
    return run(arguments, Inputs(texts))


def records(outcome: Outcome) -> FrozenList[UnitRecord]:
    (row,) = outcome.lines
    return FrozenList(parsed_json(row, list[UnitRecord]))


def keyed(
    files: Mapping[str, str] = FILES,
    tier: str = "commit",
    toolchain: str = "cargo 1.95.0-nightly",
) -> FrozenOrderedDict[str, str]:
    return keyed_from(outcome(files, tier=tier, toolchain=toolchain))


def keyed_from(result: Outcome) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(
        (f"{check} {scope}", key)
        for kind, *fields in records(result)
        if kind == "unit"
        for check, scope, key in (fields,)
    )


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


def rerun(*paths: str, tier: str = "commit") -> FrozenList[str]:
    return changed_keys(keyed(tier=tier), keyed(edited(*paths), tier=tier))


PROJECT_UNITS = ("exceptions .", "format .")


def test_request_reads_the_listing_suites_exceptions_metadata_and_pins() -> (
    None
):
    arguments = ("rust", "step", "l", "--metadata=m.json", "--pins=t.env")
    assert reads(request(arguments, Inputs())) == (
        Request(
            FrozenList((
                "l",
                "checks.toml",
                "exceptions.toml",
                "m.json",
                "t.env",
            ))
        )
    )
    assert reads(request(("python", "step", "l"), Inputs())) == Request(
        FrozenList(("l", "checks.toml", "exceptions.toml"))
    )


def test_each_check_is_a_unit_of_the_project_or_of_each_package() -> None:
    assert tuple(keyed()) == (
        "exceptions .",
        "format .",
        *PACKAGE_UNITS,
        "suite scrub",
        "suite wasm",
    )


def test_the_run_lists_packages_and_the_suites_of_its_tier() -> None:
    assert FrozenList(
        record
        for record in records(outcome(tier="step"))
        if next(iter(record)) != "unit"
    ) == (
        ("package", "proto"),
        ("package", "client"),
        ("package", "home"),
        ("package", "app"),
        ("suite", "scrub", "tools/scrub.py --check"),
        ("suite", "wasm", "tools/wasm.sh"),
        ("suite", "browser", "tools/e2e.sh"),
    )
    assert outcome(tier="step").status == 0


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
    projects = "exceptions,format,shell-share"
    before = keyed_from(
        outcome({**FILES, "CLAUDE.md": "doc"}, tier="step", projects=projects)
    )
    after = keyed_from(
        outcome(
            {**edited(path), "CLAUDE.md": "doc"}, tier="step", projects=projects
        )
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
    projects = "format,shell-share"
    before = keyed_from(outcome(projects=projects))
    after = keyed_from(outcome({**FILES, path: "changed"}, projects=projects))
    assert FrozenOrderedSet(("format .", "shell-share .")) <= FrozenOrderedSet(
        changed_keys(before, after)
    )


def test_rust_project_keys_keep_workspace_inputs_when_metadata_is_missing() -> (
    None
):
    projects = "format,shell-share"
    before = keyed_from(outcome(projects=projects, metadata="{}"))
    after = keyed_from(
        outcome(edited("web/src/app.ts"), projects=projects, metadata="{}")
    )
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
    newer = keyed(toolchain="cargo 1.96.0-nightly")
    assert changed_keys(keys, newer) == tuple(keys)
    changed = keyed_from(outcome(standards="other"))
    assert changed_keys(keys, changed) == tuple(keys)


def test_a_key_does_not_depend_on_the_tier() -> None:
    commit, step = keyed(), keyed(tier="step")
    assert all(step.get(unit) == key for unit, key in commit.items())


def test_suite_problems_are_reported() -> None:
    result = outcome(suites="[other]\n")
    assert (
        "problem",
        "checks.toml: unknown table `other`; fix: remove it, or make it a [[suite]]",
    ) in records(result)
    assert result.status == 1


def test_a_project_without_packages_has_only_project_units() -> None:
    texts = FrozenOrderedDict({"l": listing(FILES)})
    arguments = (
        "python",
        "step",
        "l",
        "--standards=s",
        "--toolchain=uv",
        "--project=lint",
        "--package=test",
    )
    (record,) = records(run(arguments, Inputs(texts)))
    assert len(record) == 4
    kind, check, scope, _ = record
    assert (kind, check, scope) == ("unit", "lint", ".")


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
        workspace(metadata_of(METADATA)),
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
        context, "suite tools/scrub.py --check", "scrub", digest((scrub,))
    )
    assert len(FrozenOrderedSet(keys.values())) == len(keys)


def test_a_generated_input_changes_every_typescript_key() -> None:
    arguments = (
        "typescript",
        "step",
        "l",
        "--project=lint,test",
        "--paths=lint=*.ts",
    )
    direct = keyed_from(run(arguments, Inputs()))
    generated = keyed_from(run((*arguments, "--input-key=first"), Inputs()))
    changed = keyed_from(run((*arguments, "--input-key=second"), Inputs()))
    assert changed_keys(direct, generated) == ("lint .", "test .")
    assert changed_keys(generated, changed) == ("lint .", "test .")


def test_a_tool_s_version_may_hold_an_equals_sign() -> None:
    arguments = ("python", "step", "l", "--project=lint", "--tool=lint=a=b")
    (record,) = records(run(arguments, Inputs()))
    expected = key(
        Context("python", "", "", FrozenOrderedDict({"lint": "a=b"})),
        "lint",
        ".",
        fingerprint(()),
    )
    assert record == ("unit", "lint", ".", expected)


def test_a_record_s_path_may_hold_a_tab() -> None:
    assert parse_record("100644 abc 0\ta\tb") == File("a\tb", "100644 abc")


def test_a_tool_s_version_is_in_its_check_s_keys_only() -> None:
    changed = changed_keys(keyed(), keyed_from(outcome(lint="clippy 0.1.96")))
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
        (scope, key)
        for kind, *fields in records(outcome(tier="step", pins=pins))
        if kind == "unit"
        for check, scope, key in (fields,)
        if check == "suite"
    )


def test_a_suite_s_key_holds_the_pins_of_its_tools() -> None:
    before = suite_keys(PINS)
    after = suite_keys(PINS.replace("26.13.1", "26.14.0"))
    assert changed_keys(before, after) == ("browser",)
    assert suite_keys(PINS.replace("DX=0.7.10", "DX=0.8.0")) == before


def test_a_suite_naming_an_unpinned_tool_is_a_problem() -> None:
    result = outcome(pins="DX=0.7.10\n")
    assert (
        "problem",
        "checks.toml: suite 3 names no pinned tool `NODE`; fix: pin `NODE` in tools.env, or remove it from `tools`",
    ) in records(result)
    assert result.status == 1


PYTHON_FILES = FrozenOrderedDict({
    "pyproject.toml": "a1",
    "exceptions.toml": "a2",
    "uv.lock": "a3",
    "pkg/core.py": "b1",
    "pkg/test_core.py": "b2",
    "tests/test_core.py": "c1",
    "conftest.py": "c2",
})


def python_keys(
    *edits: str, exceptions: str = ""
) -> FrozenOrderedDict[str, str]:
    files = FrozenOrderedDict(
        (path, "f" if path in edits else blob)
        for path, blob in PYTHON_FILES.items()
    )
    arguments = (
        "python",
        "commit",
        "listing",
        "--project=lint,unused,unused-tests",
        "--side=unused=sources",
        "--side=unused-tests=tests",
    )
    texts = {"listing": listing(files), "exceptions.toml": exceptions}
    result = run(arguments, Inputs(FrozenOrderedDict(texts)))
    return FrozenOrderedDict(
        (check, key)
        for kind, *fields in records(result)
        if kind == "unit"
        for check, _, key in (fields,)
    )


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


def module_keys(*edits: str) -> FrozenOrderedDict[str, str]:
    files = FrozenOrderedDict(
        (path, "f" if path in edits else blob)
        for path, blob in MODULE_FILES.items()
    )
    arguments = ("python", "release", "listing", "--module=mutation")
    result = run(
        arguments, Inputs(FrozenOrderedDict({"listing": listing(files)}))
    )
    return FrozenOrderedDict(
        (scope, key)
        for kind, *fields in records(result)
        if kind == "unit"
        for _, scope, key in (fields,)
    )


def module_rerun(*paths: str) -> FrozenList[str]:
    return changed_keys(module_keys(), module_keys(*paths))


def test_every_source_file_of_the_language_is_a_module() -> None:
    assert FrozenList(module_keys()) == ("pkg/core.py", "pkg/shell.py")


def test_modules_with_the_same_content_have_distinct_keys() -> None:
    core, shell = module_keys("pkg/core.py", "pkg/shell.py").values()
    assert core != shell


def test_two_checks_of_one_module_have_distinct_keys() -> None:
    arguments = ("python", "release", "listing", "--module=mutation,fuzz")
    texts = FrozenOrderedDict({"listing": listing(MODULE_FILES)})
    units = FrozenList(
        fields
        for kind, *fields in records(run(arguments, Inputs(texts)))
        if kind == "unit"
    )
    assert FrozenList((check, scope) for check, scope, _ in units) == (
        ("mutation", "pkg/core.py"),
        ("mutation", "pkg/shell.py"),
        ("fuzz", "pkg/core.py"),
        ("fuzz", "pkg/shell.py"),
    )
    assert len(FrozenOrderedSet(key for _, _, key in units)) == len(units)


def test_a_source_file_reruns_its_module_only() -> None:
    assert module_rerun("pkg/core.py") == ("pkg/core.py",)
    assert module_rerun("pkg/shell.py") == ("pkg/shell.py",)


def test_a_test_or_a_config_reruns_every_module() -> None:
    every = FrozenList(module_keys())
    for path in ("tests/test_core.py", "conftest.py", "pyproject.toml"):
        assert module_rerun(path) == every, path
    assert module_rerun("web/app.ts") == every


def test_a_file_no_check_reads_reruns_no_module() -> None:
    assert module_rerun("README.md", "docs/notes.txt") == ()


def test_no_check_of_modules_gives_no_module_units() -> None:
    assert FrozenList(python_keys()) == ("lint", "unused", "unused-tests")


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
    arguments = (
        "python",
        "commit",
        "listing",
        "--project=lint,workflows",
        "--paths=workflows=.github/**,exceptions.toml",
    )
    texts = FrozenOrderedDict({
        "listing": listing(files),
        "tsconfig.json": (
            '{"files":["app.ts"],"compilerOptions":{"types":[],"noResolve":true,'
            '"module":"esnext","libReplacement":false}}'
        ),
    })
    return FrozenOrderedDict(
        (check, key)
        for kind, *fields in records(run(arguments, Inputs(texts)))
        if kind == "unit"
        for check, _, key in (fields,)
    )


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


def side_problems(*sides: str) -> Outcome:
    arguments = ("python", "commit", "listing", "--project=unused", *sides)
    return run(
        arguments, Inputs(FrozenOrderedDict({"listing": listing(PYTHON_FILES)}))
    )


def test_an_unknown_side_is_a_problem() -> None:
    result = side_problems("--side=unused=test")
    assert (
        "problem",
        "--side=unused=test: unknown side `test`; fix: name `sources` or `tests`",
    ) in records(result)
    assert result.status == 1


def test_a_side_for_a_check_outside_the_project_checks_is_a_problem() -> None:
    result = side_problems("--side=unused-tests=tests")
    assert (
        "problem",
        (
            "--side=unused-tests=tests: `unused-tests` is not a check of"
            " --project; fix: add it to --project, or remove the side"
        ),
    ) in records(result)
    assert result.status == 1


def test_known_sides_of_project_checks_are_no_problem() -> None:
    assert side_problems("--side=unused=sources").status == 0


def test_paths_for_a_check_outside_the_project_checks_are_a_problem() -> None:
    result = side_problems("--paths=workflows=.github/**")
    assert (
        "problem",
        (
            "--paths=workflows=.github/**: `workflows` is not a check of"
            " --project; fix: add it to --project, or remove the paths"
        ),
    ) in records(result)
    assert result.status == 1


@pytest.mark.parametrize("record", ["100644 abc 0", "100644 abc 0\t"])
def test_a_record_requires_a_path(record: str) -> None:
    with pytest.raises(ValueError, match="Git index record has no path"):
        _ = parse_record(record)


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
    index = listing(FrozenOrderedDict((file, "a1") for file in texts))
    result = run(
        (
            "typescript",
            "commit",
            "index",
            "--project=format",
            "--typescript-format",
        ),
        Inputs(texts | {"index": index}),
    )
    assert result.status == 0
    assert tuple(keyed_from(result)) == ("format .",)


def measurement_keys(
    files: Mapping[str, str], *, generated: str = ""
) -> FrozenOrderedDict[str, str]:
    arguments = (
        "typescript",
        "commit",
        "listing",
        "--project=api",
        "--source-candidate=api",
        f"--input-key={generated}",
    )
    texts = FrozenOrderedDict({
        "listing": listing(files),
        "tsconfig.json": (
            '{"files":["app.ts"],"compilerOptions":{"types":[],"noResolve":true,'
            '"module":"esnext","libReplacement":false}}'
        ),
    })
    return FrozenOrderedDict(
        (scope, unit_key)
        for kind, *fields in records(run(arguments, Inputs(texts)))
        if kind == "unit"
        for _, scope, unit_key in (fields,)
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
