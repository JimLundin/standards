import pytest
from checks.base.schema import InvalidInputError, Malformed

from standards_python.rules.pyproject import Pyproject, load_pyproject


def test_a_missing_pyproject_loads_the_defaults() -> None:
    assert load_pyproject(None) == Pyproject()


def test_a_malformed_pyproject_is_named_by_its_default_path() -> None:
    with pytest.raises(InvalidInputError, match=r"^pyproject\.toml: bad$"):
        _ = load_pyproject(Malformed(message="bad"))


def test_a_malformed_pyproject_is_named_by_its_given_path() -> None:
    with pytest.raises(InvalidInputError, match=r"^sub/pyproject\.toml: bad$"):
        _ = load_pyproject(Malformed(message="bad"), path="sub/pyproject.toml")
