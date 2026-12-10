from checks.plan import digests
from checks.plan.command_checks import line
from checks.plan.declaration import Check
from checks.plan.keys import Facts, keys
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_testkit.check_keys import CHECKS_TEXT, FILES, files_of
from standards_testkit.helpers import PINS, load, load_command_checks
from standards_testkit.keyed import TRUE, context, files, labelled

from standards_rust.rules.cargo import workspace
from standards_rust.rules.inputs import workspace_files
from tests.test_attribution import METADATA
from tests.texts import read_metadata


def test_packages_and_command_checks_key_their_inputs() -> None:
    metadata = read_metadata(METADATA)
    names = FrozenList(package.name for package in workspace(metadata))
    loaded = load_command_checks(CHECKS_TEXT, language="rust", packages=names)
    packages = workspace_files(
        files_of(FILES),
        metadata=metadata,
        packages=workspace(metadata),
        loaded=loaded,
        exceptions=load(None),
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
            Check(name="lint", scope="packages", run=TRUE),
            Check(
                name="core",
                scope="packages",
                run=TRUE,
                packages=FrozenList(("proto",)),
            ),
        ),
        command_checks=loaded,
    )
    plain = digests.Context(
        language="rust", standards="tree", toolchain="uv 0.13.8"
    )
    listed = files(FILES)
    expected = FrozenOrderedDict({
        **{
            f"lint {name}": digests.key(
                plain, check="lint", scope=name, inputs=inputs
            )
            for name, inputs in packages.items()
        },
        "core proto": digests.key(
            plain, check="core", scope="proto", inputs=packages.get("proto", "")
        ),
        **{
            f"command {command_check.name}": digests.key(
                plain,
                check=f"command {line(command_check)}",
                scope=command_check.name,
                inputs=digests.digest((
                    digests.command_check_inputs(
                        command_check,
                        files=listed,
                        packages=packages,
                        tools=FrozenList(
                            f"{tool}={PINS.version(tool)}"
                            for tool in command_check.tools
                        ),
                    ),
                    digests.read_by_globs(listed, globs=command_check.reads),
                )),
            )
            for command_check in loaded.entries
        },
    })
    assert labelled(found) == expected
