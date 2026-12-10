from dataclasses import replace
from typing import Final
lazy from collections.abc import Mapping, Sequence

from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
from standards_testkit.check_keys import (
    CHECKS_TEXT,
    FILES,
    ROOT,
    Given,
    changed_keys,
)
from standards_testkit.helpers import load_command_checks
from standards_testkit.keyed import TRUE
from standards_testkit.planned import labelled

from checks.base.git_index import File
from checks.plan import digests
from checks.plan.command_checks import CommandCheck
from checks.plan.declaration import Check, Rule
from checks.plan.digests import Context, digest, key
lazy from checks.base.sides import Side
lazy from checks.plan import declaration


def test_command_check_problems_are_reported() -> None:
    loaded = load_command_checks(
        "[other]\n", language="rust", packages=FrozenList()
    )
    assert loaded.problems == (
        "checks.toml: unknown table `other`; fix: remove it, or make it a [[check]]",
    )


def test_a_project_without_packages_has_only_project_checks() -> None:
    declared = (
        Check(name="lint", scope="project", run=TRUE),
        Check(name="test", scope="packages", run=TRUE),
    )
    given = Given(
        language="python", standards="s", toolchain="uv", command_checks=""
    )
    assert FrozenList(labelled(FILES, declared=declared, given=given)) == (
        "lint .",
    )


def test_a_generated_input_changes_every_typescript_key() -> None:
    declared = (
        Check(
            name="lint", scope="project", run=TRUE, paths=FrozenList(("*.ts",))
        ),
        Check(name="test", scope="project", run=TRUE),
    )

    def generated(input_key: str) -> FrozenOrderedDict[str, str]:
        given = Given(
            language="typescript", generated=input_key, command_checks=""
        )
        return labelled(FrozenOrderedDict(), declared=declared, given=given)

    direct, first, second = map(generated, ("", "first", "second"))
    assert changed_keys(direct, after=first) == ("lint .", "test .")
    assert changed_keys(first, after=second) == ("lint .", "test .")


def test_a_command_check_naming_an_unpinned_tool_is_a_problem() -> None:
    ghostly = CHECKS_TEXT.replace('tools = ["NODE"]', 'tools = ["GHOST"]')
    loaded = load_command_checks(
        ghostly, language="rust", packages=FrozenList(("app",))
    )
    assert (
        "checks.toml: check 3 names no pinned tool `GHOST`; fix: pin `GHOST` in tools.env, or remove it from `tools`"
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


def side_check(check: str, side: Side | None = None) -> Check:
    return Check(name=check, scope="project", run=TRUE, side=side)


PYTHON_CHECKS: Final = (
    side_check("lint"),
    side_check("unused", "sources"),
    side_check("unused-tests", "tests"),
)


def project_keys(
    files: Mapping[str, str], declared: Sequence[Check], exceptions: str = ""
) -> FrozenOrderedDict[str, str]:
    chosen = Given(language="python", exceptions=exceptions, command_checks="")
    return FrozenOrderedDict(
        (name, check_key)
        for label, check_key in labelled(
            files, declared=declared, given=chosen
        ).items()
        for name, _, _ in (label.partition(" "),)
    )


def python_keys(
    *edits: str, exceptions: str = ""
) -> FrozenOrderedDict[str, str]:
    files = FrozenOrderedDict(
        (path, "f" if path in edits else blob)
        for path, blob in PYTHON_FILES.items()
    )
    return project_keys(files, PYTHON_CHECKS, exceptions)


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


def module_check(check: str, modules: Sequence[str] = MODULES) -> Check:
    return Check(
        name=check, scope="modules", run=TRUE, packages=FrozenList(modules)
    )


MUTATION: Final = module_check("mutation")


def module_keys(
    *edits: str, declared: Sequence[Check] = (MUTATION,)
) -> FrozenOrderedDict[str, str]:
    files = FrozenOrderedDict(
        (path, "f" if path in edits else blob)
        for path, blob in MODULE_FILES.items()
    )
    chosen = Given(language="python", command_checks="")
    return labelled(files, declared=declared, given=chosen)


def module_rerun(*paths: str) -> FrozenList[str]:
    return FrozenList(
        scope
        for check in changed_keys(module_keys(), after=module_keys(*paths))
        for _, _, scope in (check.partition(" "),)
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
    found = module_keys(
        declared=(module_check("mutation"), module_check("fuzz"))
    )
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
    workflows = Check(
        name="workflows",
        scope="project",
        run=TRUE,
        paths=FrozenList((".github/**", "exceptions.toml")),
    )
    return project_keys(files, (side_check("lint"), workflows))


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
    assert digests.package_inputs(
        files, owners=owners, edges=edges, excluded=()
    ) == (
        digests.package_inputs(
            files,
            owners=FrozenOrderedDict({**owners, "Cargo.toml": ""}),
            edges=edges,
            excluded=(),
        )
    )
    assert digests.package_inputs(
        files, owners=owners, edges=edges, excluded=()
    ) != (
        digests.package_inputs(
            (library,), owners=owners, edges=edges, excluded=()
        )
    )


COMMAND_CHECK_FILES: Final = FrozenList((
    File(path="tools/check.py", blob="100644 a"),
    File(path="web/app.ts", blob="100644 b"),
    File(path="src/lib.rs", blob="100644 c"),
))
COMMAND_CHECK_PACKAGES: Final = FrozenOrderedDict({
    "app": "app inputs",
    "core": "core inputs",
})
SCOPED: Final = CommandCheck(
    name="e2e",
    command=FrozenList(("e2e",)),
    owns=FrozenList(("web/**",)),
    paths=FrozenList(("tools/*.py",)),
    packages=FrozenList(("app",)),
)


def command_check_read(
    files: Sequence[File] = COMMAND_CHECK_FILES,
    packages: Mapping[str, str] = COMMAND_CHECK_PACKAGES,
    command_check: CommandCheck = SCOPED,
) -> str:
    return digests.command_check_inputs(
        command_check, files=files, packages=packages, tools=("NODE=26.13.1",)
    )


def changed_file(path: str) -> FrozenList[File]:
    return FrozenList(
        File(path=file.path, blob="100644 e") if file.path == path else file
        for file in COMMAND_CHECK_FILES
    )


def test_a_command_check_without_paths_or_packages_reads_every_file() -> None:
    always = CommandCheck(name="e2e", command=FrozenList(("e2e",)))
    assert command_check_read(command_check=always) == digest((
        digests.fingerprint(COMMAND_CHECK_FILES),
        "NODE=26.13.1",
    ))
    assert command_check_read(
        changed_file("src/lib.rs"), command_check=always
    ) != (command_check_read(command_check=always))


def test_a_command_check_reads_its_owned_and_named_paths_and_packages() -> None:
    assert command_check_read() == digest((
        digests.read_by_globs(
            COMMAND_CHECK_FILES, globs=("web/**", "tools/*.py")
        ),
        "app inputs",
        "NODE=26.13.1",
    ))
    assert (
        command_check_read(changed_file("src/lib.rs")) == command_check_read()
    )
    assert (
        command_check_read(changed_file("web/app.ts")) != command_check_read()
    )
    assert (
        command_check_read(changed_file("tools/check.py"))
        != command_check_read()
    )
    other_core = FrozenOrderedDict({
        **COMMAND_CHECK_PACKAGES,
        "core": "changed",
    })
    assert command_check_read(packages=other_core) == command_check_read()
    other_app = FrozenOrderedDict({**COMMAND_CHECK_PACKAGES, "app": "changed"})
    assert command_check_read(packages=other_app) != command_check_read()


def test_an_excluded_file_no_package_owns_is_in_no_package_input() -> None:
    edges = FrozenOrderedDict({"a": FrozenList[str]()})
    owners = FrozenOrderedDict({"a/lib.rs": "a"})

    def inputs(blob: str, manifest: str = "m") -> FrozenOrderedDict[str, str]:
        files = (
            File(path="Cargo.toml", blob=f"100644 {manifest}"),
            File(path="web/app.ts", blob=f"100644 {blob}"),
            File(path="a/lib.rs", blob="100644 l"),
        )
        return digests.package_inputs(
            files, owners=owners, edges=edges, excluded=("web/app.ts",)
        )

    assert inputs("x") == inputs("y")
    assert inputs("x") != inputs("x", manifest="n")


def test_a_folder_s_source_modules_are_its_python_files_under_src() -> None:
    assert digests.in_src("checks", path="checks/src/checks/cli.py")
    assert not digests.in_src("checks", path="checks/src/checks/data.toml")
    assert not digests.in_src("checks", path="checks/tool.py")
    assert not digests.in_src("checks", path="other/src/checks/cli.py")


def test_a_rule_row_runs_over_the_whole_project_by_default() -> None:
    assert Rule(judge="judge") == Rule(
        judge="judge", scope="project", side=None, inputs=None
    )
