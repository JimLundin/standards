from dataclasses import replace
from typing import Final
lazy from collections.abc import Mapping, Sequence

import pytest
from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
from standards_testkit.helpers import load_suites
from standards_testkit.keyed import TRUE
from standards_testkit.planned import labelled
from standards_testkit.unit_keys import FILES, ROOT, SUITES, Given, changed_keys

from checks.base.git_index import File, parse_record
from checks.plan import units
from checks.plan.declaration import Rule, Unit
from checks.plan.suites import Suite
from checks.plan.units import Context, digest, key
lazy from checks.base.sides import Side
lazy from checks.plan import declaration


def test_suite_problems_are_reported() -> None:
    loaded = load_suites(
        "[other]\n", language="rust", packages=FrozenList(), pinned=FrozenList()
    )
    assert loaded.problems == (
        "checks.toml: unknown table `other`; fix: remove it, or make it a [[check]]",
    )


def test_a_project_without_packages_has_only_project_units() -> None:
    declared = (
        Unit(check="lint", scope="project", run=TRUE),
        Unit(check="test", scope="packages", run=TRUE),
    )
    given = Given(language="python", standards="s", toolchain="uv", suites="")
    assert FrozenList(labelled(FILES, declared=declared, given=given)) == (
        "lint .",
    )


def test_a_generated_input_changes_every_typescript_key() -> None:
    declared = (
        Unit(
            check="lint", scope="project", run=TRUE, paths=FrozenList(("*.ts",))
        ),
        Unit(check="test", scope="project", run=TRUE),
    )

    def generated(input_key: str) -> FrozenOrderedDict[str, str]:
        given = Given(language="typescript", generated=input_key, suites="")
        return labelled(FrozenOrderedDict(), declared=declared, given=given)

    direct, first, second = map(generated, ("", "first", "second"))
    assert changed_keys(direct, after=first) == ("lint .", "test .")
    assert changed_keys(first, after=second) == ("lint .", "test .")


def test_a_record_s_path_may_hold_a_tab() -> None:
    assert parse_record("100644 abc 0\ta\tb") == File(
        path="a\tb", blob="100644 abc"
    )


@pytest.mark.parametrize(
    "record", FrozenList(("100644 abc 0", "100644 abc 0\t"))
)
def test_a_record_requires_a_path(record: str) -> None:
    with pytest.raises(ValueError, match=r"^Git index record has no path$"):
        _ = parse_record(record)


def test_a_suite_naming_an_unpinned_tool_is_a_problem() -> None:
    loaded = load_suites(
        SUITES,
        language="rust",
        packages=FrozenList(("app",)),
        pinned=FrozenList(("DX",)),
    )
    assert (
        "checks.toml: check 3 names no pinned tool `NODE`; fix: pin `NODE` in tools.env, or remove it from `tools`"
    ) in loaded.problems


PYTHON_FILES: Final = FrozenOrderedDict({
    "pyproject.toml": "a1",
    "exceptions.toml": "a2",
    "uv.lock": "a3",
    "pkg/core.py": "b1",
    "pkg/test_core.py": "b2",
    "tests/test_core.py": "c1",
    "conftest.py": "c2",
})


def side_unit(check: str, side: Side | None = None) -> Unit:
    return Unit(check=check, scope="project", run=TRUE, side=side)


PYTHON_UNITS: Final = (
    side_unit("lint"),
    side_unit("unused", "sources"),
    side_unit("unused-tests", "tests"),
)


def project_keys(
    files: Mapping[str, str], declared: Sequence[Unit], exceptions: str = ""
) -> FrozenOrderedDict[str, str]:
    chosen = Given(language="python", exceptions=exceptions, suites="")
    return FrozenOrderedDict(
        (check, unit_key)
        for unit, unit_key in labelled(
            files, declared=declared, given=chosen
        ).items()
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
    return changed_keys(python_keys(), after=python_keys(*paths))


def test_a_source_file_reruns_the_sources_side_only() -> None:
    assert python_rerun("pkg/core.py") == ("lint", "unused")


def test_a_test_file_reruns_the_tests_side_only() -> None:
    for path in ("tests/test_core.py", "pkg/test_core.py", "conftest.py"):
        assert python_rerun(path) == ("lint", "unused-tests"), path


def test_the_config_reruns_both_sides() -> None:
    for path in ("pyproject.toml", "exceptions.toml"):
        assert python_rerun(path) == ("lint", "unused", "unused-tests"), path


MODULE_FILES: Final = FrozenOrderedDict({
    **PYTHON_FILES,
    "pkg/shell.py": "b3",
    "README.md": "d1",
    "docs/notes.txt": "d2",
    "web/app.ts": "d3",
})


MODULES: Final = ("pkg/core.py", "pkg/shell.py")


def module_unit(check: str, modules: Sequence[str] = MODULES) -> Unit:
    return Unit(
        check=check, scope="modules", run=TRUE, packages=FrozenList(modules)
    )


MUTATION: Final = module_unit("mutation")


def module_keys(
    *edits: str, declared: Sequence[Unit] = (MUTATION,)
) -> FrozenOrderedDict[str, str]:
    files = FrozenOrderedDict(
        (path, "f" if path in edits else blob)
        for path, blob in MODULE_FILES.items()
    )
    chosen = Given(language="python", suites="")
    return labelled(files, declared=declared, given=chosen)


def module_rerun(*paths: str) -> FrozenList[str]:
    return FrozenList(
        scope
        for unit in changed_keys(module_keys(), after=module_keys(*paths))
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
    assert changed_keys(before, after=after) == ("mutation pkg/core.py",)


def test_an_unmapped_test_still_reruns_every_module() -> None:
    reaching = (replace(MUTATION, reached=core_tests),)
    for path in ("conftest.py", "pkg/test_core.py", "pyproject.toml"):
        before = module_keys(declared=reaching)
        after = module_keys(path, declared=reaching)
        assert len(changed_keys(before, after=after)) == len(MODULES), path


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
        assert changed_keys(before, after=after) == (
            "lint",
            "unused",
            "unused-tests",
        )
    before = python_keys(exceptions=exceptions)
    after = python_keys("tests/test_core.py", exceptions=exceptions)
    assert changed_keys(before, after=after) == ("lint", "unused-tests")


WORKFLOW_FILES: Final = FrozenOrderedDict({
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
        check="workflows",
        scope="project",
        run=TRUE,
        paths=FrozenList((".github/**", "exceptions.toml")),
    )
    return project_keys(files, (side_unit("lint"), workflows))


def test_a_check_with_paths_reruns_only_on_those_files() -> None:
    for path in (
        ".github/workflows/ci.yml",
        ".github/actions/setup/action.yml",
        "exceptions.toml",
    ):
        assert changed_keys(workflow_keys(), after=workflow_keys(path)) == (
            "lint",
            "workflows",
        ), path
    assert changed_keys(
        workflow_keys(), after=workflow_keys("pkg/core.py")
    ) == ("lint",)


def test_a_check_without_a_side_reruns_on_any_file() -> None:
    assert all("lint" in python_rerun(path) for path in PYTHON_FILES)


def test_mixed_unused_glob_keys_the_other_side_for_its_owner() -> None:
    exceptions = (
        '[[exception]]\npath = "pkg/*.py"\nrule = "unused"\nreason = "r"\n'
    )
    before = python_keys(exceptions=exceptions)
    after = python_keys("tests/test_core.py", exceptions=exceptions)
    assert changed_keys(before, after=after) == (
        "lint",
        "unused",
        "unused-tests",
    )


def test_a_key_hashes_its_fields_and_only_a_given_input_key() -> None:
    plain = Context(language="rust", standards="tree", toolchain="cargo")
    fields = ("rust", "lint", ".", "tree", "cargo", "in")
    assert (
        key(plain, check="lint", scope=".", inputs="in") == digest(fields)[:40]
    )
    generated = replace(plain, input_key="gen")
    assert (
        key(generated, check="lint", scope=".", inputs="in")
        == digest((*fields, "gen"))[:40]
    )


def test_a_file_no_package_owns_is_common_to_every_package() -> None:
    library = File(path="a/lib.rs", blob="100644 b")
    files = FrozenList((File(path="Cargo.toml", blob="100644 a"), library))
    edges = FrozenOrderedDict({"a": FrozenList[str]()})
    owners = FrozenOrderedDict({"a/lib.rs": "a"})
    assert units.package_inputs(
        files, owners=owners, edges=edges, excluded=()
    ) == (
        units.package_inputs(
            files,
            owners=FrozenOrderedDict({**owners, "Cargo.toml": ""}),
            edges=edges,
            excluded=(),
        )
    )
    assert units.package_inputs(
        files, owners=owners, edges=edges, excluded=()
    ) != (
        units.package_inputs(
            (library,), owners=owners, edges=edges, excluded=()
        )
    )


SUITE_FILES: Final = FrozenList((
    File(path="tools/check.py", blob="100644 a"),
    File(path="web/app.ts", blob="100644 b"),
    File(path="src/lib.rs", blob="100644 c"),
))
SUITE_PACKAGES: Final = FrozenOrderedDict({
    "app": "app inputs",
    "core": "core inputs",
})
SCOPED: Final = Suite(
    name="e2e",
    command=FrozenList(("e2e",)),
    owns=FrozenList(("web/**",)),
    paths=FrozenList(("tools/*.py",)),
    packages=FrozenList(("app",)),
)


def suite_read(
    files: Sequence[File] = SUITE_FILES,
    packages: Mapping[str, str] = SUITE_PACKAGES,
    suite: Suite = SCOPED,
) -> str:
    return units.suite_inputs(
        suite, files=files, packages=packages, tools=("NODE=26.13.1",)
    )


def changed_file(path: str) -> FrozenList[File]:
    return FrozenList(
        File(path=file.path, blob="100644 e") if file.path == path else file
        for file in SUITE_FILES
    )


def test_a_suite_without_paths_or_packages_reads_every_file() -> None:
    always = Suite(name="e2e", command=FrozenList(("e2e",)))
    assert suite_read(suite=always) == digest((
        units.fingerprint(SUITE_FILES),
        "NODE=26.13.1",
    ))
    assert suite_read(changed_file("src/lib.rs"), suite=always) != (
        suite_read(suite=always)
    )


def test_a_suite_reads_its_owned_and_named_paths_and_packages() -> None:
    assert suite_read() == digest((
        units.read_by_globs(SUITE_FILES, globs=("web/**", "tools/*.py")),
        "app inputs",
        "NODE=26.13.1",
    ))
    assert suite_read(changed_file("src/lib.rs")) == suite_read()
    assert suite_read(changed_file("web/app.ts")) != suite_read()
    assert suite_read(changed_file("tools/check.py")) != suite_read()
    other_core = FrozenOrderedDict({**SUITE_PACKAGES, "core": "changed"})
    assert suite_read(packages=other_core) == suite_read()
    other_app = FrozenOrderedDict({**SUITE_PACKAGES, "app": "changed"})
    assert suite_read(packages=other_app) != suite_read()


def test_an_excluded_file_no_package_owns_is_in_no_package_input() -> None:
    edges = FrozenOrderedDict({"a": FrozenList[str]()})
    owners = FrozenOrderedDict({"a/lib.rs": "a"})

    def inputs(blob: str, manifest: str = "m") -> FrozenOrderedDict[str, str]:
        files = (
            File(path="Cargo.toml", blob=f"100644 {manifest}"),
            File(path="web/app.ts", blob=f"100644 {blob}"),
            File(path="a/lib.rs", blob="100644 l"),
        )
        return units.package_inputs(
            files, owners=owners, edges=edges, excluded=("web/app.ts",)
        )

    assert inputs("x") == inputs("y")
    assert inputs("x") != inputs("x", manifest="n")


def test_a_folder_s_source_modules_are_its_python_files_under_src() -> None:
    assert units.in_src("checks", path="checks/src/checks/cli.py")
    assert not units.in_src("checks", path="checks/src/checks/data.toml")
    assert not units.in_src("checks", path="checks/tool.py")
    assert not units.in_src("checks", path="other/src/checks/cli.py")


def test_a_rule_row_runs_over_the_whole_project_by_default() -> None:
    assert Rule(judge="judge") == Rule(
        judge="judge", scope="project", side=None, inputs=None
    )
