lazy from collections.abc import Mapping, Sequence

from ordered import FrozenList, FrozenOrderedDict

from checks.base.git_index import Entry, Snapshot, listing, records
from checks.base.values import Inputs
from checks.plan.declaration import Command, Context, Sources, Unit, Verdict
from checks.plan.keys import Facts, Keys, keys
from checks.plan.suites import Suites, load
from checks.plan.units import project_files, run
from checks.rules.rust.cargo import read_metadata, workspace
from tests.helpers import assert_lines_name_the_fix
from tests.test_units import FILES, METADATA, PINS, SUITES, keyed_from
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
TSCONFIG = (
    '{"files":["app.ts"],"compilerOptions":{"types":[],"noResolve":true,'
    '"module":"esnext","libReplacement":false}}'
)
TYPESCRIPT_FILES = FrozenOrderedDict({
    "app.ts": "a1",
    "app.spec.ts": "a2",
    "tsconfig.json": "a3",
})
NO_SUITES = Suites(FrozenList(), FrozenList())


def snapshot(files: Mapping[str, str], prefix: str = "") -> Snapshot:
    entries = FrozenList(
        Entry(f"{prefix}{path}", "100644", f"{blob:0<40}")
        for path, blob in files.items()
    )
    outside = Entry("outside.txt", "100644", "f" * 40)
    worktree = entries + ((outside,) if prefix else ())
    return Snapshot("/work", prefix, "tree", entries, worktree, FrozenList())


def context(files: Mapping[str, str], prefix: str = "") -> Context:
    return Context(
        "/work", "/standards", VERSIONS, snapshot(files, prefix), "/logs"
    )


def facts(language: Language = "python", **given: str) -> Facts:
    return Facts(
        language=language,
        tier="commit",
        standards="tree",
        toolchain="uv 0.13.8",
        generated=given.get("generated", ""),
        packages=FrozenOrderedDict(),
        exceptions=given.get("exceptions"),
        config=given.get("config", ""),
    )


def unit(check: str, *tools: str) -> Unit:
    return Unit(check, "commit", "project", TRUE, tools=FrozenList(tools))


def labelled(found: Keys) -> FrozenOrderedDict[str, str]:
    assert not found.errors
    return FrozenOrderedDict(
        (f"{check} {scope}", key) for (check, scope), key in found.keys.items()
    )


def bash_keys(
    language: Language,
    files: Mapping[str, str],
    arguments: Sequence[str],
    **texts: str,
) -> FrozenOrderedDict[str, str]:
    listed = records(snapshot(files).worktree).decode()
    assert len(listing(listed)) == len(files)
    command = (
        language,
        "commit",
        "listing",
        "--standards=tree",
        "--toolchain=uv 0.13.8",
        "--pins=tools.env",
        *arguments,
    )
    pins = "".join(f"{name}={pin}\n" for name, pin in VERSIONS.items())
    given = FrozenOrderedDict({"listing": listed, "tools.env": pins, **texts})
    return keyed_from(run(command, Inputs(given)))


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
PYTHON_ARGUMENTS = (
    "--project=format,lint,unused,unused-tests,workflows",
    "--tool=format=0.17.6",
    "--tool=workflows=1.7.12,0.11.0",
    "--side=unused=sources",
    "--side=unused-tests=tests",
    "--paths=workflows=.github/**,exceptions.toml",
)


def test_project_units_get_the_keys_the_units_command_derives() -> None:
    found = labelled(
        keys(facts(), context(PYTHON_FILES), PYTHON_UNITS, NO_SUITES)
    )
    assert found == bash_keys("python", PYTHON_FILES, PYTHON_ARGUMENTS)
    assert len(FrozenList(found.values())) == len(PYTHON_UNITS)
    assert found.get("unused .") != found.get("lint .")


def test_the_keys_read_the_project_files_without_their_folder() -> None:
    inside = keys(
        facts(), context(PYTHON_FILES, "part/"), PYTHON_UNITS, NO_SUITES
    )
    assert labelled(inside) == bash_keys(
        "python", PYTHON_FILES, PYTHON_ARGUMENTS
    )


def test_exceptions_pair_the_unused_sides_and_share_named_files() -> None:
    for exceptions in (MIXED, NAMED):
        found = keys(
            facts(exceptions=exceptions),
            context(PYTHON_FILES),
            PYTHON_UNITS,
            NO_SUITES,
        )
        assert labelled(found) == bash_keys(
            "python",
            PYTHON_FILES,
            PYTHON_ARGUMENTS,
            **{"exceptions.toml": exceptions},
        )
    plain = keys(facts(), context(PYTHON_FILES), PYTHON_UNITS, NO_SUITES)
    mixed = keys(
        facts(exceptions=MIXED), context(PYTHON_FILES), PYTHON_UNITS, NO_SUITES
    )
    assert plain.keys.get(("unused", ".")) != mixed.keys.get(("unused", "."))


def test_suites_get_the_keys_the_units_command_derives() -> None:
    metadata = read_metadata(METADATA)
    names = FrozenList(package.name for package in workspace(metadata))
    pinned = FrozenList(("NODE", "DX"))
    packages = project_files(
        listing(records(snapshot(FILES).worktree).decode()),
        metadata,
        workspace(metadata),
        load(SUITES, "rust", names, pinned),
        Inputs(),
    ).packages
    for tier in ("commit", "release"):
        given = Facts(
            "rust",
            tier,
            "tree",
            "uv 0.13.8",
            "",
            FrozenOrderedDict(packages),
            None,
            "",
        )
        found = keys(
            given,
            context(FILES),
            (
                Unit("lint", "commit", "packages", TRUE),
                Unit(
                    "core",
                    "commit",
                    "packages",
                    TRUE,
                    packages=FrozenList(("proto",)),
                ),
            ),
            load(SUITES, "rust", names, pinned),
        )
        expected = keyed_from(
            run(
                (
                    "rust",
                    tier,
                    "listing",
                    "--standards=tree",
                    "--toolchain=uv 0.13.8",
                    "--pins=tools.env",
                    "--metadata=m.json",
                    "--package=lint,core",
                ),
                Inputs(
                    FrozenOrderedDict({
                        "listing": records(snapshot(FILES).worktree).decode(),
                        "tools.env": PINS,
                        "m.json": METADATA,
                        "checks.toml": SUITES,
                    })
                ),
            )
        )
        covered = FrozenOrderedDict(
            (name, key)
            for name, key in expected.items()
            if not name.startswith("core ") or name == "core proto"
        )
        assert labelled(found) == covered
        assert len(covered) < len(expected)


def test_a_sources_unit_gets_the_second_key_of_the_units_command() -> None:
    probe = bool
    api = Unit(
        "api",
        "commit",
        "project",
        TRUE,
        tools=FrozenList(("NODE",)),
        sources=Sources("linux sensitive", probe, probe),
    )
    arguments = (
        "--project=api,lint",
        "--tool=api=26.13.1",
        "--source-candidate=api",
        "--source-host=linux sensitive",
        "--input-key=generated",
    )
    found = labelled(
        keys(
            facts("typescript", generated="generated", config=TSCONFIG),
            context(TYPESCRIPT_FILES),
            (api, unit("lint")),
            NO_SUITES,
        )
    )
    assert found == bash_keys(
        "typescript", TYPESCRIPT_FILES, arguments, **{"tsconfig.json": TSCONFIG}
    )
    assert tuple(found) == ("api .", "api @sources", "lint .")


def test_a_project_without_a_closed_config_has_no_sources_key() -> None:
    api = Unit(
        "api", "commit", "project", TRUE, sources=Sources("host", bool, bool)
    )
    found = keys(
        facts("typescript"), context(TYPESCRIPT_FILES), (api,), NO_SUITES
    )
    assert tuple(labelled(found)) == ("api .",)


def base(given: Context) -> str | None:
    return f"jscpd 4 {given.standards}"


def owned(given: Context) -> str | None:
    return f"inputs of {given.project}"


def untaken(_: Context) -> str | None:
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
    expected = bash_keys(
        "python",
        PYTHON_FILES,
        ("--project=duplication", "--tool=duplication=jscpd 4 /standards"),
    )
    assert found.get("duplication .") == expected.get("duplication .")
    other = labelled(keys(facts(), context({}), (versioned, fed), NO_SUITES))
    assert found.get("format .") == other.get("format .")
    assert found.get("duplication .") != other.get("duplication .")


def test_a_fingerprint_that_cannot_be_taken_is_an_error_with_no_keys() -> None:
    for broken in (
        Unit("mode", "commit", "project", TRUE, version=untaken),
        Unit("format", "commit", "project", TRUE, inputs=untaken),
    ):
        found = keys(
            facts(), context(PYTHON_FILES), (unit("lint"), broken), NO_SUITES
        )
        assert not found.keys
        (error,) = found.errors
        assert broken.check in error
        assert_lines_name_the_fix(found.errors)


def test_a_declared_verdict_and_a_project_out_of_git_have_no_key() -> None:
    declared = Unit("types", "commit", "project", Verdict("skipped", "none"))
    found = keys(
        facts(), context(PYTHON_FILES), (declared, unit("lint")), NO_SUITES
    )
    assert tuple(labelled(found)) == ("lint .",)
    outside = Context("/work", "/standards", VERSIONS, None, "/logs")
    assert keys(facts(), outside, (unit("lint"),), NO_SUITES) == Keys()
