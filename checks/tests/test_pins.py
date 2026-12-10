from standards_runtime.collections import FrozenOrderedDict

from checks.plan.units import pins_of


def test_pins_are_the_name_and_version_lines() -> None:
    text = "# NODE=1\nNODE=26.13.1\nlower=1\nUV=0.13.8\n"
    assert FrozenOrderedDict(pins_of(text)) == FrozenOrderedDict({
        "NODE": "26.13.1",
        "UV": "0.13.8",
    })
