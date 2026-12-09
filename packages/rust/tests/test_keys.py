from typing import Final

from checks.plan import units
from checks.plan.declaration import Unit
from checks.plan.keys import Facts, keys
from checks.plan.suites import line
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_testkit.helpers import load as load_exceptions
from standards_testkit.helpers import load_suites as load
from standards_testkit.keyed import TRUE, context, files, labelled
from standards_testkit.unit_keys import FILES, PINS, SUITES, files_of

from standards_rust.rules.cargo import workspace
from standards_rust.rules.inputs import workspace_files
from tests.test_attribution import METADATA
from tests.texts import read_metadata

PINS_OF: Final = units.pins_of(PINS)


def test_packages_and_suites_key_their_inputs() -> None:
    metadata = read_metadata(METADATA)
    names = FrozenList(package.name for package in workspace(metadata))
    loaded = load(
        SUITES,
        language="rust",
        packages=names,
        pinned=FrozenList(("NODE", "DX")),
    )
    packages = workspace_files(
        files_of(FILES),
        metadata=metadata,
        packages=workspace(metadata),
        loaded=loaded,
        exceptions=load_exceptions(None),
    ).packages
    given = Facts(
        language="rust",
        standards="tree",
        toolchain="uv 0.13.8",
        generated="",
        packages=FrozenOrderedDict(packages),
        exceptions=None,
    )
    found = keys(
        given,
        context=context(FILES),
        declared=(
            Unit(check="lint", scope="packages", run=TRUE),
            Unit(
                check="core",
                scope="packages",
                run=TRUE,
                packages=FrozenList(("proto",)),
            ),
        ),
        suites=loaded,
    )
    plain = units.Context(
        language="rust", standards="tree", toolchain="uv 0.13.8"
    )
    listed = files(FILES)
    expected = FrozenOrderedDict({
        **{
            f"lint {name}": units.key(
                plain, check="lint", scope=name, inputs=inputs
            )
            for name, inputs in packages.items()
        },
        "core proto": units.key(
            plain, check="core", scope="proto", inputs=packages.get("proto", "")
        ),
        **{
            f"suite {suite.name}": units.key(
                plain,
                check=f"suite {line(suite)}",
                scope=suite.name,
                inputs=units.digest((
                    units.suite_inputs(
                        suite,
                        files=listed,
                        packages=packages,
                        tools=FrozenList(
                            f"{tool}={PINS_OF.get(tool, '')}"
                            for tool in suite.tools
                        ),
                    ),
                    units.read_by_globs(listed, globs=suite.reads),
                )),
            )
            for suite in loaded.entries
        },
    })
    assert labelled(found) == expected
