import pytest

from checks.rules.python.mutmut import mutant_names, mutant_result

KEY = "app.core.x_f__mutmut_1"


@pytest.mark.parametrize(
    "status", ["not checked", "check was interrupted by user", "skipped"]
)
def test_an_unfinished_mutant_is_incomplete(status: str) -> None:
    assert mutant_result(f"    {KEY}: {status}", {}).incomplete


@pytest.mark.parametrize("status", ["survived", "no tests", "timeout"])
def test_a_finished_mutant_is_complete(status: str) -> None:
    assert not mutant_result(f"    {KEY}: {status}", {}).incomplete


def test_a_mutant_belongs_to_the_file_its_metadata_names() -> None:
    result = mutant_result(f"{KEY}: survived", {KEY: "lib/app/core.py"})
    assert result.file == "lib/app/core.py"
    assert result.paths == ("lib/app/core.py",)


def test_a_mutant_without_metadata_belongs_to_its_module_files() -> None:
    result = mutant_result(f"{KEY}: survived", {})
    assert result.file is None
    assert result.paths == (
        "src/app/core.py",
        "src/app/core/__init__.py",
        "app/core.py",
        "app/core/__init__.py",
    )


def test_a_status_ends_at_the_first_separator() -> None:
    result = mutant_result(f"{KEY}: skipped: odd", {KEY: "app/core.py"})
    assert result.file == "app/core.py"
    assert not result.incomplete


def test_a_dotted_directory_stays_in_the_mutant_name() -> None:
    name = "app.v2.core.x"
    assert mutant_names("src/app.v2/core.py") == (f"{name}_", f"{name}ǁ")
