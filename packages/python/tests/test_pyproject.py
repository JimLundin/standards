from checks.base.schema import Malformed
from standards_runtime.results import Err, Ok

from standards_python.rules.pyproject import Pyproject, load_pyproject


def test_a_missing_pyproject_loads_the_defaults() -> None:
    assert load_pyproject(None) == Ok(value=Pyproject())


def test_a_malformed_pyproject_is_named_by_its_default_path() -> None:
    assert load_pyproject(Err(error=Malformed(message="bad"))) == Err(
        error=Malformed(message="pyproject.toml: bad")
    )


def test_a_malformed_pyproject_is_named_by_its_given_path() -> None:
    assert load_pyproject(
        Err(error=Malformed(message="bad")), path="sub/pyproject.toml"
    ) == Err(error=Malformed(message="sub/pyproject.toml: bad"))
