from importlib.metadata import version

from standards_testkit.helpers import PINS


def test_the_python_language_runs_vulture_at_its_pin() -> None:
    assert version("vulture") == PINS.VULTURE
