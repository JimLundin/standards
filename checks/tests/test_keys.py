from dataclasses import replace
from functools import partial
from pathlib import Path
from re import IGNORECASE, escape
from re import compile as regex
from typing import Final
lazy from collections.abc import Mapping, Sequence

from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
from standards_testkit.fixes import assert_lines_name_the_fix
from standards_testkit.helpers import NO_REPOSITORY, PINS
from standards_testkit.helpers import load_suites as load
from standards_testkit.keyed import (
    NO_SUITES,
    TRUE,
    context,
    derived,
    files,
    labelled,
    unit,
)
from standards_testkit.planned import facts
from standards_testkit.unit_keys import changed_keys
from standards_testkit.worktrees import repository, write

from checks import cli
from checks.base.imports import Module, Source, scanned, source
from checks.base.values import Passed, Reason, Skipped, Verdict
from checks.plan import units
from checks.plan.declaration import Context, Sources, Unit, UnreadableError
from checks.plan.keys import Keys, callables, keys, modules_of
from checks.runtime import keying

PYTHON_FILES: Final = FrozenOrderedDict({
    "pkg/core.py": "a1",
    "tests/test_core.py": "a2",
    ".github/workflows/ci.yml": "a3",
    "exceptions.toml": "a4",
    "README.md": "a5",
})
MIXED: Final = (
    '[[exception]]\npath = "**/*.py"\nrule = "unused"\nreason = "r"\n'
)
NAMED: Final = (
    '[[exception]]\npath = "tests/test_core.py"\nrule = "unused"\n'
    'names = ["helper"]\nreason = "r"\n'
)
READING_SUITES: Final = """
[[check]]
name = "cases"
command = ["true"]
reads = ["outside.txt"]

[[check]]
name = "own"
command = ["true"]
"""


def python_keys(
    shared: Sequence[str] = (), *, paired: bool = False
) -> FrozenOrderedDict[str, str]:
    listed = files(PYTHON_FILES)
    return FrozenOrderedDict({
        "format .": derived(
            "python",
            check="format",
            inputs=units.fingerprint(listed),
            tool=PINS.RUFF,
        ),
        "lint .": derived(
            "python", check="lint", inputs=units.fingerprint(listed)
        ),
        "unused .": derived(
            "python",
            check="unused",
            inputs=units.project_inputs(
                listed, side=None if paired else "sources", shared=shared
            ),
        ),
        "unused-tests .": derived(
            "python",
            check="unused-tests",
            inputs=units.project_inputs(listed, side="tests", shared=shared),
        ),
        "workflows .": derived(
            "python",
            check="workflows",
            inputs=units.read_by_globs(
                listed, globs=(".github/**", "exceptions.toml")
            ),
            tool=f"{PINS.ACTIONLINT},{PINS.SHELLCHECK}",
        ),
    })


PYTHON_UNITS: Final = (
    unit("format", "RUFF"),
    unit("lint"),
    Unit(check="unused", scope="project", run=TRUE, side="sources"),
    Unit(check="unused-tests", scope="project", run=TRUE, side="tests"),
    Unit(
        check="workflows",
        scope="project",
        run=TRUE,
        tools=FrozenList(("ACTIONLINT", "SHELLCHECK")),
        paths=FrozenList((".github/**", "exceptions.toml")),
    ),
)


def test_project_units_key_their_tools_side_and_paths() -> None:
    found = labelled(
        keys(
            facts(),
            context=context(PYTHON_FILES),
            declared=PYTHON_UNITS,
            suites=NO_SUITES,
        )
    )
    assert found == python_keys()
    assert len(FrozenList(found.values())) == len(PYTHON_UNITS)
    assert found.get("unused .") != found.get("lint .")


def test_the_keys_read_the_project_files_without_their_folder() -> None:
    inside = keys(
        facts(),
        context=context(PYTHON_FILES, prefix="part/"),
        declared=PYTHON_UNITS,
        suites=NO_SUITES,
    )
    assert labelled(inside) == python_keys()


def test_exceptions_pair_the_unused_sides_and_share_named_files() -> None:
    for exceptions, expected in (
        (MIXED, python_keys(paired=True)),
        (NAMED, python_keys(("tests/test_core.py",))),
    ):
        found = keys(
            facts(exceptions=exceptions),
            context=context(PYTHON_FILES),
            declared=PYTHON_UNITS,
            suites=NO_SUITES,
        )
        assert labelled(found) == expected
    plain = keys(
        facts(),
        context=context(PYTHON_FILES),
        declared=PYTHON_UNITS,
        suites=NO_SUITES,
    )
    mixed = keys(
        facts(exceptions=MIXED),
        context=context(PYTHON_FILES),
        declared=PYTHON_UNITS,
        suites=NO_SUITES,
    )
    assert plain.keys.get(("unused", ".")) != mixed.keys.get(("unused", "."))


def test_a_suite_s_key_holds_the_repository_files_it_reads() -> None:
    loaded = load(READING_SUITES, language="python", packages=None)

    def suite_keys(outside_blob: str) -> FrozenOrderedDict[str, str]:
        found = keys(
            facts(),
            context=context(
                PYTHON_FILES, prefix="app/", outside_blob=outside_blob
            ),
            declared=(),
            suites=loaded,
        )
        return labelled(found)

    before, after = suite_keys("f"), suite_keys("e")
    assert changed_keys(before, after=after) == ("suite cases",)


def base(given: Context) -> str | None:
    return f"jscpd 4 {given.standards}"


def owned(given: Context) -> str | None:
    return f"inputs of {given.project}"


def untaken(_: Context) -> str | None:
    return None


def test_a_fingerprint_takes_the_place_of_the_pins_or_the_listing() -> None:
    versioned = Unit(
        check="duplication",
        scope="project",
        run=TRUE,
        tools=FrozenList(("RUFF",)),
        version=base,
    )
    fed = Unit(check="format", scope="project", run=TRUE, inputs=owned)
    found = labelled(
        keys(
            facts(),
            context=context(PYTHON_FILES),
            declared=(versioned, fed),
            suites=NO_SUITES,
        )
    )
    assert found.get("duplication .") == derived(
        "python",
        check="duplication",
        inputs=units.fingerprint(files(PYTHON_FILES)),
        tool="jscpd 4 /standards",
    )
    other = labelled(
        keys(
            facts(),
            context=context(FrozenOrderedDict()),
            declared=(versioned, fed),
            suites=NO_SUITES,
        )
    )
    assert found.get("format .") == other.get("format .")
    assert found.get("duplication .") != other.get("duplication .")


def test_a_fingerprint_that_cannot_be_taken_is_an_error_with_no_keys() -> None:
    for broken in (
        Unit(check="mode", scope="project", run=TRUE, version=untaken),
        Unit(check="format", scope="project", run=TRUE, inputs=untaken),
    ):
        found = keys(
            facts(),
            context=context(PYTHON_FILES),
            declared=(unit("lint"), broken),
            suites=NO_SUITES,
        )
        assert not found.keys
        (error,) = found.errors
        assert error == (
            f"could not fingerprint what {broken.check} reads; fix: read what"
            " its gate printed, and run the gate again"
        )
        assert_lines_name_the_fix(found.errors)


def unreadable(_: Context) -> str | None:
    cause = UnicodeDecodeError("utf-8", b"\xe9", 0, 1, "invalid start byte")
    raise UnreadableError(path="app.py", cause=cause)


def test_a_unit_that_meets_a_file_not_in_utf8_has_no_key() -> None:
    found = keys(
        facts(),
        context=context(PYTHON_FILES),
        declared=(
            unit("lint"),
            Unit(check="format", scope="project", run=TRUE, inputs=unreadable),
        ),
        suites=NO_SUITES,
    )
    assert not found.errors
    assert FrozenList(labelled(found)) == ("lint .",)


def test_a_declared_verdict_has_no_key_and_a_project_out_of_git_names_why() -> (
    None
):
    declared = Unit(
        check="types",
        scope="project",
        run=Verdict(status=Skipped(reason=Reason(text="none"))),
    )
    found = keys(
        facts(),
        context=context(PYTHON_FILES),
        declared=(declared, unit("lint")),
        suites=NO_SUITES,
    )
    assert FrozenList(labelled(found)) == ("lint .",)
    outside = Context(
        project="/work",
        standards="/standards",
        pins=PINS,
        snapshot=NO_REPOSITORY,
        logs="/logs",
    )
    assert keys(
        facts(), context=outside, declared=(unit("lint"),), suites=NO_SUITES
    ) == Keys(errors=FrozenList((NO_REPOSITORY.error.message,)))


LANGUAGE_NAMES: Final = regex(
    r"\b(python|rust|typescript|cargo|npm|uv)\b", IGNORECASE
)


HOST_INTERPRETER: Final = "pins.py"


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
        check="mutation",
        scope="modules",
        run=TRUE,
        tools=FrozenList(("RUFF",)),
        packages=FrozenList(("pkg/core.py",)),
    )
    found = labelled(
        keys(
            facts(),
            context=context(PYTHON_FILES),
            declared=(mutation,),
            suites=NO_SUITES,
        )
    )
    inputs = units.module_inputs(
        files(PYTHON_FILES), names=("pkg/core.py",), reached=FrozenOrderedDict()
    )
    assert found == FrozenOrderedDict({
        "mutation pkg/core.py": units.key(
            units.Context(
                language="python",
                standards="tree",
                toolchain="uv 0.13.8",
                tools=FrozenOrderedDict({"mutation": PINS.RUFF}),
            ),
            check="mutation",
            scope="pkg/core.py",
            inputs=inputs.get("pkg/core.py", ""),
        )
    })


def sourced(inputs: str | None) -> Unit:
    return Unit(
        check="api",
        scope="project",
        run=TRUE,
        tools=FrozenList(("NODE",)),
        sources=Sources(
            host="linux sensitive",
            available=bool,
            proven=bool,
            inputs=lambda given: (
                f"{inputs} {given.project}" if inputs is not None else None
            ),
        ),
    )


def test_a_sources_unit_gets_a_second_key_from_its_source_inputs() -> None:
    found = labelled(
        keys(
            facts(generated="generated"),
            context=context(PYTHON_FILES),
            declared=(sourced("candidate inputs"), unit("lint")),
            suites=NO_SUITES,
        )
    )
    whole = units.fingerprint(files(PYTHON_FILES))
    assert found == FrozenOrderedDict({
        "api .": derived(
            "python",
            check="api",
            inputs=whole,
            tool=PINS.NODE,
            generated="generated",
        ),
        "api @sources": units.key(
            units.Context(
                language="python",
                standards="tree",
                toolchain="uv 0.13.8",
                tools=FrozenOrderedDict({"api": "26.13.1"}),
                input_key="generated",
            ),
            check="api",
            scope=units.SOURCE_CANDIDATE,
            inputs=units.digest(("linux sensitive", "candidate inputs /work")),
        ),
        "lint .": derived(
            "python", check="lint", inputs=whole, tool="", generated="generated"
        ),
    })


def test_a_sources_unit_without_source_inputs_has_only_its_project_key() -> (
    None
):
    found = keys(
        facts(),
        context=context(PYTHON_FILES),
        declared=(sourced(None),),
        suites=NO_SUITES,
    )
    assert FrozenList(labelled(found)) == ("api .",)


PACKAGES: Final = FrozenOrderedDict({
    "proto": "proto inputs",
    "client": "client inputs",
    "app": "app inputs",
})
PACKAGE_SUITES: Final = """
[[check]]
name = "wasm"
command = ["tools/wasm.sh"]
tools = ["NODE"]
owns = ["web/**"]
packages = ["client"]
"""


def test_packages_and_suites_key_the_package_inputs_they_are_given() -> None:
    loaded = load(
        PACKAGE_SUITES, language="rust", packages=FrozenList(PACKAGES)
    )
    declared = (
        Unit(
            check="lint",
            scope="packages",
            run=TRUE,
            tools=FrozenList(("NODE",)),
        ),
        Unit(
            check="core",
            scope="packages",
            run=TRUE,
            packages=FrozenList(("proto",)),
        ),
    )
    given = replace(facts("rust"), packages=PACKAGES)
    found = labelled(
        keys(
            given,
            context=context(PYTHON_FILES),
            declared=declared,
            suites=loaded,
        )
    )
    plain = units.Context(
        language="rust", standards="tree", toolchain="uv 0.13.8"
    )
    linted = units.Context(
        language="rust",
        standards="tree",
        toolchain="uv 0.13.8",
        tools=FrozenOrderedDict({"lint": "26.13.1"}),
    )
    listed = files(PYTHON_FILES)
    (wasm,) = loaded.entries
    assert found == FrozenOrderedDict({
        **{
            f"lint {name}": units.key(
                linted, check="lint", scope=name, inputs=inputs
            )
            for name, inputs in PACKAGES.items()
        },
        "core proto": units.key(
            plain, check="core", scope="proto", inputs="proto inputs"
        ),
        "suite wasm": units.key(
            plain,
            check="suite tools/wasm.sh",
            scope="wasm",
            inputs=units.digest((
                units.suite_inputs(
                    wasm,
                    files=listed,
                    packages=PACKAGES,
                    tools=("NODE=26.13.1",),
                ),
                units.read_by_globs(listed, globs=()),
            )),
        ),
    })


SHARED: Final = "checks/src/checks/base/shared.py"
APART: Final = "checks/src/checks/base/apart.py"
RULE: Final = "packages/python/src/standards_python/rules/rule.py"
RUNNER: Final = "checks/src/checks/runtime/runner.py"
TEST: Final = "tests/test_core.py"
IMPORTS_SHARED: Final = "from checks.base import shared\n"
OWN_SUITE: Final = load(READING_SUITES, language="python", packages=None)


def ruled(_: Context) -> str | None:
    return "inputs"


def coded(
    blobs: Mapping[str, str], test: str = IMPORTS_SHARED
) -> FrozenOrderedDict[str, str]:
    standards = FrozenOrderedDict({
        Module(
            path=RUNNER, origin=source("src/checks/runtime/runner.py"), text=""
        ): "r",
        Module(
            path=RULE,
            origin=Source(module=ruled.__module__),
            text=IMPORTS_SHARED,
        ): "u",
        Module(
            path=SHARED, origin=source("src/checks/base/shared.py"), text=""
        ): "s",
        Module(
            path=APART, origin=source("src/checks/base/apart.py"), text=""
        ): "a",
    })
    code = units.code(
        FrozenOrderedDict(
            (module, blobs.get(module.path, blob))
            for module, blob in standards.items()
        ),
        project=FrozenList((
            Module(path=TEST, origin=source(TEST), text=test),
        )),
        tests=FrozenOrderedSet((TEST,)),
        always=("checks.runtime.runner",),
    )
    rule = Unit(check="rule", scope="project", run=TRUE, inputs=ruled)
    tool = Unit(check="tool", scope="project", run=TRUE)
    found = keys(
        replace(facts(), code=code, gate=FrozenList((ruled.__module__,))),
        context=context(PYTHON_FILES),
        declared=(rule, tool),
        suites=OWN_SUITE,
    )
    return labelled(found)


def test_a_key_holds_only_the_standard_modules_its_code_imports() -> None:
    before = coded(FrozenOrderedDict())
    everything = ("rule .", "tool .", "suite cases", "suite own")
    assert coded(FrozenOrderedDict({APART: "edited"})) == before
    assert (
        changed_keys(before, after=coded(FrozenOrderedDict({SHARED: "edited"})))
        == everything
    )
    assert changed_keys(
        before, after=coded(FrozenOrderedDict({RULE: "edited"}))
    ) == ("rule .", "tool .")
    assert (
        changed_keys(before, after=coded(FrozenOrderedDict({RUNNER: "edited"})))
        == everything
    )


def test_a_project_test_that_launches_a_module_reaches_every_module() -> None:
    launching = "import subprocess\n"
    assert changed_keys(
        coded(FrozenOrderedDict(), launching),
        after=coded(FrozenOrderedDict({APART: "edited"}), launching),
    ) == ("rule .", "tool .", "suite cases", "suite own")


def stepped(_context: Context, **_: Sequence[str]) -> Verdict:
    return Verdict(status=Passed())


def probed(_: Context) -> bool:
    return True


def reaching(_: Context) -> Mapping[str, FrozenList[str]] | None:
    return None


def test_a_callable_s_modules_are_those_of_the_function_it_wraps() -> None:
    assert FrozenList(modules_of(ruled)) == (__name__,)
    assert FrozenList(modules_of(partial(ruled))) == (__name__,)
    assert FrozenList(modules_of(partial(partial(ruled)))) == (__name__,)
    assert FrozenList(modules_of(Verdict)) == ("checks.base.values",)


def adapted(*given: object, **named: object) -> object:
    return (given, named)


def test_a_partial_s_modules_include_the_functions_it_is_given() -> None:
    judge = partial(adapted, "check", Verdict, FrozenList(("a",)))
    assert FrozenList(modules_of(judge)) == (__name__, "checks.base.values")
    given = partial(adapted, judge=partial(escape, "x"))
    assert FrozenList(modules_of(given)) == (__name__, "re")


def test_a_unit_s_callables_are_its_step_and_every_function_it_names() -> None:
    sources = Sources(
        host="host",
        available=probed,
        proven=partial(probed),
        inputs=partial(ruled),
    )
    full = Unit(
        check="rule",
        scope="project",
        run=stepped,
        version=partial(ruled),
        inputs=ruled,
        reached=reaching,
        sources=sources,
    )
    assert FrozenList(callables(full)) == (
        stepped,
        full.version,
        ruled,
        reaching,
        probed,
        sources.proven,
        sources.inputs,
    )
    assert (
        FrozenList(callables(Unit(check="rule", scope="project", run=TRUE)))
        == ()
    )
    verdict = Unit(
        check="rule",
        scope="project",
        run=Verdict(status=Skipped(reason=Reason(text="none"))),
        inputs=ruled,
    )
    assert FrozenList(callables(verdict)) == (ruled,)


CLI: Final = "src/pkg/cli.py"
MAIN: Final = "src/pkg/__main__.py"
CORE: Final = "src/pkg/core.py"
CLI_FILES: Final = FrozenOrderedDict({
    "pyproject.toml": "p1",
    MAIN: "m1",
    CLI: "c1",
    CORE: "k1",
    "tests/test_cli.py": "t1",
    "tests/test_core.py": "t2",
})


def closures(_: Context) -> Mapping[str, FrozenList[str]]:
    return FrozenOrderedDict({
        MAIN: FrozenList((MAIN, CLI, CORE)),
        CLI: FrozenList((CLI, CORE)),
        CORE: FrozenList((CORE,)),
        "tests/test_cli.py": FrozenList((CLI, CORE)),
        "tests/test_core.py": FrozenList((CORE,)),
    })


def mutation_keys(
    edited: Mapping[str, str], standard: Mapping[str, str]
) -> FrozenOrderedDict[str, str]:
    standards = FrozenOrderedDict({
        Module(
            path=RUNNER, origin=source("src/checks/runtime/runner.py"), text=""
        ): "r",
        Module(
            path=SHARED, origin=source("src/checks/base/shared.py"), text=""
        ): "s",
    })
    code = units.code(
        FrozenOrderedDict(
            (module, standard.get(module.path, blob))
            for module, blob in standards.items()
        ),
        project=FrozenList((
            Module(path=TEST, origin=source(TEST), text=IMPORTS_SHARED),
        )),
        tests=FrozenOrderedSet((TEST,)),
        always=("checks.runtime.runner",),
    )
    mutation = Unit(
        check="mutation",
        scope="modules",
        run=TRUE,
        packages=FrozenList((MAIN, CLI, CORE)),
        reached=closures,
    )
    return labelled(
        keys(
            replace(facts(), code=code),
            context=context(FrozenOrderedDict({**CLI_FILES, **edited})),
            declared=(mutation, Unit(check="tool", scope="project", run=TRUE)),
            suites=NO_SUITES,
        )
    )


def test_a_module_s_key_changes_with_its_imports_and_its_tests_only() -> None:
    before = mutation_keys(FrozenOrderedDict(), FrozenOrderedDict())
    assert changed_keys(
        before,
        after=mutation_keys(
            FrozenOrderedDict({CLI: "c2"}), FrozenOrderedDict()
        ),
    ) == (f"mutation {MAIN}", f"mutation {CLI}", "tool .")
    assert changed_keys(
        before,
        after=mutation_keys(
            FrozenOrderedDict({"tests/test_cli.py": "t3"}), FrozenOrderedDict()
        ),
    ) == (f"mutation {CLI}", f"mutation {CORE}", "tool .")
    assert changed_keys(
        before,
        after=mutation_keys(
            FrozenOrderedDict({"pyproject.toml": "p2"}), FrozenOrderedDict()
        ),
    ) == (FrozenList(before))


def test_a_module_s_key_holds_none_of_the_standards_its_project_imports() -> (
    None
):
    before = mutation_keys(FrozenOrderedDict(), FrozenOrderedDict())
    edited = mutation_keys(
        FrozenOrderedDict(), FrozenOrderedDict({SHARED: "edited"})
    )
    assert changed_keys(before, after=edited) == ("tool .",)
    assert changed_keys(
        before,
        after=mutation_keys(
            FrozenOrderedDict(), FrozenOrderedDict({RUNNER: "edited"})
        ),
    ) == (FrozenList(before))


def test_warming_a_folder_scans_each_python_file_for_the_forked_parts(
    tmp_path: Path,
) -> None:
    root = repository(tmp_path)
    write(
        root,
        files=FrozenOrderedDict({
            "a.py": "a = 1\n",
            "b.py": "b = 1\n",
            "c.md": "c = 1\n",
        }),
    )
    scanned.cache_clear()
    keying.warmed(str(root))
    assert scanned.cache_info().currsize == 2
