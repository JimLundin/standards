from importlib.metadata import version

from checks.base.values import required
from checks.plan.units import pins_of
from standards_testkit.helpers import STANDARDS


def test_the_python_gate_runs_vulture_at_its_pin() -> None:
    pins = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
    assert version("vulture") == required(pins, key="VULTURE")
