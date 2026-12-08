import re
from dataclasses import replace
from pathlib import Path
lazy from collections.abc import Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet
from standards_testkit.fixes import assert_lines_name_the_fix
from standards_testkit.helpers import exception_document
from standards_testkit.helpers import load_suites as load

from checks import cli
from checks.base.git_index import Entry, File, Snapshot, project
from checks.base.imports import Module, Source, source
from checks.base.values import Verdict
from checks.plan import units
from checks.plan.declaration import Command, Context, Sources, Unit
from checks.plan.keys import Facts, Keys, keys
from checks.plan.suites import Suites
from checks.runtime import keying
from tests.test_units import changed_keys
lazy from checks.base.sides import Language

TRUE = Command(FrozenList(("true",)))
VERSIONS = FrozenOrderedDict({
    "NODE": "26.13.1",
    "DX": "0.7.10",
    "RUFF": "0.17.6",
    "ACTIONLINT": "1.7.12",
    "SHELLCHECK": "0.11.0",
})
PYTHON_FILES = FrozenOrderedDict({
    "pkg/core.py": "a1",
    "tests/test_core.py": "a2",
    ".github/workflows/ci.yml": "a3",
    "exceptions.toml": "a4",
    "README.md": "a5",
})
MIXED = '[[exception]]\npath = "**/*.py"\nrule = "unused"\nreason = "r"\n'
NAMED = (
    '[[exception]]\npath = "tests/test_core.py"\nrule = "unused"\n'
    'names = ["helper"]\nreason = "r"\n'
)
READING_SUITES = """
[[suite]]
name = "cases"
command = ["true"]
reads = ["outside.txt"]
[[suite.when]]
tier = "commit"

[[suite]]
name = "own"
command = ["true"]
[[suite.when]]
tier = "commit"
"""
NO_SUITES = Suites(FrozenList(), FrozenList())


def snapshot(
    files: Mapping[str, str], prefix: str = "", outside_blob: str = "f"
) -> Snapshot:
    entries = FrozenList(
        Entry(f"{prefix}{path}", "100644", f"{blob:0<40}")
        for path, blob in files.items()
    )
    outside = Entry("outside.txt", "100644", outside_blob * 40)
    worktree = entries + ((outside,) if prefix else ())
    return Snapshot("/work", prefix, "tree", entries, worktree, FrozenList())


def context(
    files: Mapping[str, str], prefix: str = "", outside_blob: str = "f"
) -> Context:
    return Context(
        "/work",
        "/standards",
        VERSIONS,
        snapshot(files, prefix, outside_blob),
        "/logs",
    )


def facts(language: Language = "python", **given: str) -> Facts:
    return Facts(
        language=language,
        tier="commit",
        standards="tree",
        toolchain="uv 0.13.8",
        generated=given.get("generated", ""),
        packages=FrozenOrderedDict(),
        exceptions=exception_document(given.get("exceptions")),
    )


def unit(check: str, *tools: str) -> Unit:
    return Unit(check, "commit", "project", TRUE, tools=FrozenList(tools))


def labelled(found: Keys) -> FrozenOrderedDict[str, str]:
    assert not found.errors
    return FrozenOrderedDict(
        (f"{check} {scope}", key) for (check, scope), key in found.keys.items()
    )


def files(given: Mapping[str, str]) -> FrozenList[File]:
    return FrozenList(
        File(entry.path, f"{entry.mode} {entry.blob}")
        for entry in project(snapshot(given))
    )


def derived(
    language: Language,
    check: str,
    inputs: str,
    tool: str = "",
    generated: str = "",
) -> str:
    return units.key(
        units.Context(
            language,
            "tree",
            "uv 0.13.8",
            FrozenOrderedDict({check: tool} if tool else {}),
            generated,
        ),
        check,
        units.PROJECT,
        inputs,
    )


def python_keys(
    shared: Sequence[str] = (), *, paired: bool = False
) -> FrozenOrderedDict[str, str]:
    listed = files(PYTHON_FILES)
    return FrozenOrderedDict({
        "format .": derived(
            "python", "format", units.fingerprint(listed), "0.17.6"
        ),
        "lint .": derived("python", "lint", units.fingerprint(listed)),
        "unused .": derived(
            "python",
            "unused",
            units.project_inputs(listed, None if paired else "sources", shared),
        ),
        "unused-tests .": derived(
            "python",
            "unused-tests",
            units.project_inputs(listed, "tests", shared),
        ),
        "workflows .": derived(
            "python",
            "workflows",
            units.read_by_globs(listed, (".github/**", "exceptions.toml")),
            "1.7.12,0.11.0",
        ),
    })


PYTHON_UNITS = (
    unit("format", "RUFF"),
    unit("lint"),
    Unit("unused", "commit", "project", TRUE, side="sources"),
    Unit("unused-tests", "commit", "project", TRUE, side="tests"),
    Unit(
        "workflows",
        "commit",
        "project",
        TRUE,
        tools=FrozenList(("ACTIONLINT", "SHELLCHECK")),
        paths=FrozenList((".github/**", "exceptions.toml")),
    ),
)


def test_project_units_key_their_tools_side_and_paths() -> None:
    found = labelled(
        keys(facts(), context(PYTHON_FILES), PYTHON_UNITS, NO_SUITES)
    )
    assert found == python_keys()
    assert len(FrozenList(found.values())) == len(PYTHON_UNITS)
    assert found.get("unused .") != found.get("lint .")


def test_the_keys_read_the_project_files_without_their_folder() -> None:
    inside = keys(
        facts(), context(PYTHON_FILES, "part/"), PYTHON_UNITS, NO_SUITES
    )
    assert labelled(inside) == python_keys()


def test_exceptions_pair_the_unused_sides_and_share_named_files() -> None:
    for exceptions, expected in (
        (MIXED, python_keys(paired=True)),
        (NAMED, python_keys(("tests/test_core.py",))),
    ):
        found = keys(
            facts(exceptions=exceptions),
            context(PYTHON_FILES),
            PYTHON_UNITS,
            NO_SUITES,
        )
        assert labelled(found) == expected
    plain = keys(facts(), context(PYTHON_FILES), PYTHON_UNITS, NO_SUITES)
    mixed = keys(
        facts(exceptions=MIXED), context(PYTHON_FILES), PYTHON_UNITS, NO_SUITES
    )
    assert plain.keys.get(("unused", ".")) != mixed.keys.get(("unused", "."))


def test_a_suite_s_key_holds_the_repository_files_it_reads() -> None:
    loaded = load(READING_SUITES, "python", None)

    def suite_keys(outside_blob: str) -> FrozenOrderedDict[str, str]:
        found = keys(
            facts(), context(PYTHON_FILES, "app/", outside_blob), (), loaded
        )
        return labelled(found)

    before, after = suite_keys("f"), suite_keys("e")
    assert changed_keys(before, after) == ("suite cases",)


def base(given: Context) -> str | None:
    return f"jscpd 4 {given.standards}"


def owned(given: Context) -> str | None:
    return f"inputs of {given.project}"


def untaken(_: Context) -> str | None:
    return None


def scoped(given: Context) -> Mapping[str, str] | None:
    return FrozenOrderedDict({"core": f"inputs of {given.project}"})


def unscoped(_: Context) -> Mapping[str, str] | None:
    return None


def test_a_fingerprint_takes_the_place_of_the_pins_or_the_listing() -> None:
    versioned = Unit(
        "duplication",
        "commit",
        "project",
        TRUE,
        tools=FrozenList(("RUFF",)),
        version=base,
    )
    fed = Unit("format", "commit", "project", TRUE, inputs=owned)
    found = labelled(
        keys(facts(), context(PYTHON_FILES), (versioned, fed), NO_SUITES)
    )
    assert found.get("duplication .") == derived(
        "python",
        "duplication",
        units.fingerprint(files(PYTHON_FILES)),
        "jscpd 4 /standards",
    )
    other = labelled(keys(facts(), context({}), (versioned, fed), NO_SUITES))
    assert found.get("format .") == other.get("format .")
    assert found.get("duplication .") != other.get("duplication .")


def test_a_packages_unit_with_its_own_inputs_keys_the_packages_they_name() -> (
    None
):
    mutation = Unit(
        "mutation",
        "commit",
        "packages",
        TRUE,
        tools=FrozenList(("RUFF",)),
        package_inputs=scoped,
    )
    found = labelled(
        keys(facts(), context(PYTHON_FILES), (mutation,), NO_SUITES)
    )
    assert found == {
        "mutation core": units.key(
            units.Context(
                "python",
                "tree",
                "uv 0.13.8",
                FrozenOrderedDict({"mutation": "0.17.6"}),
            ),
            "mutation",
            "core",
            "inputs of /work",
        )
    }


def test_a_fingerprint_that_cannot_be_taken_is_an_error_with_no_keys() -> None:
    for broken in (
        Unit("mode", "commit", "project", TRUE, version=untaken),
        Unit("format", "commit", "project", TRUE, inputs=untaken),
        Unit("mutation", "commit", "packages", TRUE, package_inputs=unscoped),
    ):
        found = keys(
            facts(), context(PYTHON_FILES), (unit("lint"), broken), NO_SUITES
        )
        assert not found.keys
        (error,) = found.errors
        assert error == (
            f"could not fingerprint what {broken.check} reads; fix: read what"
            " its gate printed, and run the gate again"
        )
        assert_lines_name_the_fix(found.errors)


def test_a_declared_verdict_and_a_project_out_of_git_have_no_key() -> None:
    declared = Unit("types", "commit", "project", Verdict("skipped", "none"))
    found = keys(
        facts(), context(PYTHON_FILES), (declared, unit("lint")), NO_SUITES
    )
    assert tuple(labelled(found)) == ("lint .",)
    outside = Context("/work", "/standards", VERSIONS, None, "/logs")
    assert keys(facts(), outside, (unit("lint"),), NO_SUITES) == Keys()


LANGUAGE_NAMES = re.compile(
    r"\b(python|rust|typescript|cargo|npm|uv)\b", re.IGNORECASE
)


HOST_INTERPRETER = "pins.py"


def test_planning_the_runtime_and_the_command_line_name_no_language() -> None:
    runtime = Path(keying.__file__).parent
    core = (
        *sorted(Path(units.__file__).parent.glob("*.py")),
        *sorted(
            path
            for path in runtime.glob("*.py")
            if path.name != HOST_INTERPRETER
        ),
        Path(cli.__file__),
    )
    named = FrozenOrderedDict(
        (path.name, found)
        for path in core
        if (found := LANGUAGE_NAMES.findall(path.read_text(encoding="utf-8")))
    )
    assert not named


def test_module_units_key_each_module_with_their_tools() -> None:
    mutation = Unit(
        "mutation",
        "commit",
        "modules",
        TRUE,
        tools=FrozenList(("RUFF",)),
        packages=FrozenList(("pkg/core.py",)),
    )
    found = labelled(
        keys(facts(), context(PYTHON_FILES), (mutation,), NO_SUITES)
    )
    inputs = units.module_inputs(
        files(PYTHON_FILES), ("pkg/core.py",), FrozenOrderedDict()
    )
    assert found == {
        "mutation pkg/core.py": units.key(
            units.Context(
                "python",
                "tree",
                "uv 0.13.8",
                FrozenOrderedDict({"mutation": "0.17.6"}),
            ),
            "mutation",
            "pkg/core.py",
            inputs.get("pkg/core.py", ""),
        )
    }


def sourced(inputs: str | None) -> Unit:
    return Unit(
        "api",
        "commit",
        "project",
        TRUE,
        tools=FrozenList(("NODE",)),
        sources=Sources(
            "linux sensitive",
            bool,
            bool,
            lambda given: (
                f"{inputs} {given.project}" if inputs is not None else None
            ),
        ),
    )


def test_a_sources_unit_gets_a_second_key_from_its_source_inputs() -> None:
    found = labelled(
        keys(
            facts(generated="generated"),
            context(PYTHON_FILES),
            (sourced("candidate inputs"), unit("lint")),
            NO_SUITES,
        )
    )
    whole = units.fingerprint(files(PYTHON_FILES))
    assert found == {
        "api .": derived("python", "api", whole, "26.13.1", "generated"),
        "api @sources": units.key(
            units.Context(
                "python",
                "tree",
                "uv 0.13.8",
                FrozenOrderedDict({"api": "26.13.1"}),
                "generated",
            ),
            "api",
            units.SOURCE_CANDIDATE,
            units.digest(("linux sensitive", "candidate inputs /work")),
        ),
        "lint .": derived("python", "lint", whole, "", "generated"),
    }


def test_a_sources_unit_without_source_inputs_has_only_its_project_key() -> (
    None
):
    found = keys(facts(), context(PYTHON_FILES), (sourced(None),), NO_SUITES)
    assert tuple(labelled(found)) == ("api .",)


PACKAGES = FrozenOrderedDict({
    "proto": "proto inputs",
    "client": "client inputs",
    "app": "app inputs",
})
PACKAGE_SUITES = """
[[suite]]
name = "wasm"
command = ["tools/wasm.sh"]
tools = ["NODE"]
owns = ["web/**"]
[[suite.when]]
tier = "commit"
packages = ["client"]

[[suite]]
name = "browser"
command = ["tools/e2e.sh"]
[[suite.when]]
tier = "release"
"""


def test_packages_and_suites_key_the_package_inputs_they_are_given() -> None:
    loaded = load(PACKAGE_SUITES, "rust", FrozenList(PACKAGES), ("NODE",))
    declared = (
        Unit("lint", "commit", "packages", TRUE, tools=FrozenList(("NODE",))),
        Unit(
            "core", "commit", "packages", TRUE, packages=FrozenList(("proto",))
        ),
    )
    given = replace(facts("rust"), packages=PACKAGES)
    found = labelled(keys(given, context(PYTHON_FILES), declared, loaded))
    plain = units.Context("rust", "tree", "uv 0.13.8")
    linted = units.Context(
        "rust", "tree", "uv 0.13.8", FrozenOrderedDict({"lint": "26.13.1"})
    )
    listed = files(PYTHON_FILES)
    wasm, _ = loaded.entries
    (trigger,) = wasm.triggers
    assert found == {
        **{
            f"lint {name}": units.key(linted, "lint", name, inputs)
            for name, inputs in PACKAGES.items()
        },
        "core proto": units.key(plain, "core", "proto", "proto inputs"),
        "suite wasm": units.key(
            plain,
            "suite tools/wasm.sh",
            "wasm",
            units.digest((
                units.suite_inputs(
                    (trigger,), ("web/**",), listed, PACKAGES, ("NODE=26.13.1",)
                ),
                units.read_by_globs(listed, ()),
            )),
        ),
    }


SHARED = "checks/src/checks/base/shared.py"
APART = "checks/src/checks/base/apart.py"
RULE = "packages/python/src/standards_python/rules/rule.py"
RUNNER = "checks/src/checks/runtime/runner.py"
TEST = "tests/test_core.py"
IMPORTS_SHARED = "from checks.base import shared\n"
OWN_SUITE = load(READING_SUITES, "python", None)


def ruled(_: Context) -> str | None:
    return "inputs"


def coded(
    blobs: Mapping[str, str], test: str = IMPORTS_SHARED
) -> FrozenOrderedDict[str, str]:
    standards = FrozenOrderedDict({
        Module(RUNNER, source("src/checks/runtime/runner.py"), ""): "r",
        Module(RULE, Source(ruled.__module__), IMPORTS_SHARED): "u",
        Module(SHARED, source("src/checks/base/shared.py"), ""): "s",
        Module(APART, source("src/checks/base/apart.py"), ""): "a",
    })
    code = units.code(
        FrozenOrderedDict(
            (module, blobs.get(module.path, blob))
            for module, blob in standards.items()
        ),
        FrozenList((Module(TEST, source(TEST), test),)),
        FrozenOrderedSet((TEST,)),
        ("checks.runtime.runner",),
    )
    rule = Unit("rule", "commit", "project", TRUE, inputs=ruled)
    found = keys(
        replace(facts(), code=code), context(PYTHON_FILES), (rule,), OWN_SUITE
    )
    return labelled(found)


def test_a_key_holds_only_the_standard_modules_its_code_imports() -> None:
    before = coded({})
    everything = ("rule .", "suite cases", "suite own")
    assert coded({APART: "edited"}) == before
    assert changed_keys(before, coded({SHARED: "edited"})) == everything
    assert changed_keys(before, coded({RULE: "edited"})) == ("rule .",)
    assert changed_keys(before, coded({RUNNER: "edited"})) == everything


def test_a_project_test_that_launches_a_module_reaches_every_module() -> None:
    launching = "import subprocess\n"
    assert changed_keys(
        coded({}, launching), coded({APART: "edited"}, launching)
    ) == ("rule .", "suite cases", "suite own")
