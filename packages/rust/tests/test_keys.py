from checks.plan import units
from checks.plan.declaration import Unit
from checks.plan.keys import Facts, keys
from checks.plan.suites import active, line
from ordered.types import FrozenList, FrozenOrderedDict
from standards_testkit.helpers import load as load_exceptions
from standards_testkit.helpers import load_suites as load
from standards_testkit.keyed import TRUE, context, files, labelled
from standards_testkit.unit_keys import FILES, PINS, SUITES, files_of

from standards_rust.gates.rust import read_metadata
from standards_rust.rules.cargo import workspace
from standards_rust.rules.inputs import workspace_files
from tests.test_attribution import METADATA

PINS_OF = units.pins_of(PINS)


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
