import pytest

from standards_python.rules.mutmut import (
    MutmutResult,
    mutant_names,
    mutmut_results,
    status_of,
)

KEY = "app.core.x_f__mutmut_1"


@pytest.mark.parametrize(
    "status", ["not checked", "check was interrupted by user", "skipped"]
)
def test_an_unfinished_mutant_is_incomplete(status: str) -> None:
    assert MutmutResult(KEY, status, "app/core.py").incomplete()


@pytest.mark.parametrize("status", ["survived", "no tests", "timeout"])
def test_a_finished_mutant_is_complete(status: str) -> None:
    assert not MutmutResult(KEY, status, "app/core.py").incomplete()


def test_a_mutant_reads_as_its_key_and_status() -> None:
    assert MutmutResult(KEY, "survived", "a.py").text() == f"{KEY}: survived"


@pytest.mark.parametrize(
    ("code", "status"),
    [
        (0, "survived"),
        (1, "killed"),
        (3, "killed"),
        (None, "not checked"),
        (34, "skipped"),
        (-9, "segfault"),
        (99, "suspicious"),
    ],
)
def test_an_exit_code_names_its_status(code: int | None, status: str) -> None:
    assert status_of(code) == status


def test_a_mutant_belongs_to_the_file_its_metadata_names() -> None:
    metadata = {"lib/app/core.py": {KEY: 0, "app.core.x_g__mutmut_1": 1}}
    assert mutmut_results(metadata) == (
        MutmutResult(KEY, "survived", "lib/app/core.py"),
    )


def test_a_dotted_directory_stays_in_the_mutant_name() -> None:
    name = "app.v2.core.x"
    assert mutant_names("src/app.v2/core.py") == (f"{name}_", f"{name}ǁ")
