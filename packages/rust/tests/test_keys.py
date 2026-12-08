lazy from collections.abc import Mapping

from checks.base.git_index import Entry, File, Snapshot, project
from checks.plan import units
from checks.plan.declaration import Command, Context, Unit
from checks.plan.keys import Facts, Keys, keys
from checks.plan.suites import active, line
from ordered.types import FrozenList, FrozenOrderedDict
from standards_testkit.helpers import load as load_exceptions
from standards_testkit.helpers import load_suites as load

from standards_rust.gates.rust import read_metadata
from standards_rust.rules.cargo import workspace
from standards_rust.rules.inputs import workspace_files
from tests.test_attribution import METADATA
from tests.test_units import FILES, PINS, SUITES, files_of

TRUE = Command(FrozenList(("true",)))
VERSIONS = FrozenOrderedDict({
    "NODE": "26.13.1",
    "DX": "0.7.10",
    "RUFF": "0.17.6",
    "ACTIONLINT": "1.7.12",
    "SHELLCHECK": "0.11.0",
})
PINS_OF = units.pins_of(PINS)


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


def test_packages_and_suites_key_their_inputs_at_the_tier() -> None:
    metadata = read_metadata(METADATA)
    names = FrozenList(package.name for package in workspace(metadata))
    loaded = load(SUITES, "rust", names, FrozenList(("NODE", "DX")))
    packages = workspace_files(
        files_of(FILES),
        metadata,
        workspace(metadata),
        loaded,
        load_exceptions(None),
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
            loaded,
        )
        plain = units.Context("rust", "tree", "uv 0.13.8")
        listed = files(FILES)
        expected = FrozenOrderedDict({
            **{
                f"lint {name}": units.key(plain, "lint", name, inputs)
                for name, inputs in packages.items()
            },
            "core proto": units.key(
                plain, "core", "proto", packages.get("proto", "")
            ),
            **{
                f"suite {suite.name}": units.key(
                    plain,
                    f"suite {line(suite)}",
                    suite.name,
                    units.digest((
                        units.suite_inputs(
                            triggers,
                            suite.owns,
                            listed,
                            packages,
                            FrozenList(
                                f"{tool}={PINS_OF.get(tool, '')}"
                                for tool in suite.tools
                            ),
                        ),
                        units.read_by_globs(listed, suite.reads),
                    )),
                )
                for suite in loaded.entries
                if (triggers := active(suite, tier))
            },
        })
        assert labelled(found) == expected
        assert ("suite browser" in expected) == (tier == "release")
