from typing import Final
lazy from pathlib import Path

from checks.base.schema import Malformed
from checks.base.values import Failed, Reason, Verdict
from checks.cli import languages, unready
from standards_runtime.collections import FrozenOrderedDict
from standards_runtime.results import Err
from standards_testkit import gates
from standards_testkit.helpers import PINS, ok
from standards_testkit.worktrees import tracked_project

from standards_typescript.gates.typescript import (
    format_unit,
    tools,
    workspace_packages,
)

NOT_UTF8: Final = b'{"name": "caf\xe9"}\n'
UNREADABLE: Final = (
    "package.json is not UTF-8: invalid continuation byte at byte 13"
)
MEMBER: Final = (
    "app/package.json is not UTF-8: invalid continuation byte at byte 13"
)


def unreadable_project(root: Path) -> Path:
    project = tracked_project(
        root, files=FrozenOrderedDict({"package.json": "{}\n", "app.ts": ""})
    )
    _ = (project / "package.json").write_bytes(NOT_UTF8)
    return project


def test_the_pin_check_names_a_package_json_not_in_utf8(tmp_path: Path) -> None:
    project = unreadable_project(tmp_path)
    assert tools("/s", project=str(project)) == Err(
        error=Malformed(message=UNREADABLE)
    )
    loaded = languages().get("typescript")
    assert loaded is not None
    assert (
        unready(
            ok(loaded()),
            shell=gates.shell(project),
            pins=PINS,
            project=str(project),
        )
        == UNREADABLE
    )


def test_the_format_unit_names_a_package_json_not_in_utf8(
    tmp_path: Path,
) -> None:
    given = gates.context(unreadable_project(tmp_path / "work"))
    assert format_unit(given).run == Verdict(
        status=Failed(reason=Reason(text=UNREADABLE))
    )
    assert workspace_packages(given) == FrozenOrderedDict()


def test_the_format_unit_names_a_member_package_json_not_in_utf8(
    tmp_path: Path,
) -> None:
    project = tracked_project(
        tmp_path / "work",
        files=FrozenOrderedDict({
            "package.json": '{"workspaces": ["app"]}\n',
            "app/package.json": "{}\n",
            "app/main.ts": "",
        }),
    )
    _ = (project / "app/package.json").write_bytes(NOT_UTF8)
    given = gates.context(project)
    assert format_unit(given).run == Verdict(
        status=Failed(reason=Reason(text=MEMBER))
    )
