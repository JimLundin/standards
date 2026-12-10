from checks.runtime.pins import read_pins
from standards_runtime.collections import FrozenList
from standards_testkit.helpers import STANDARDS, present
from standards_testkit.recordings import stale

from tests.cases import RECORDED
from tests.record import COMMAND


def test_each_recording_names_the_tool_versions_tools_env_pins() -> None:
    versions = present(read_pins(STANDARDS)).versions
    assert FrozenList(stale(RECORDED, versions=versions, command=COMMAND)) == ()
