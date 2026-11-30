from checks.core.shell_data import fields, side_records
from checks.core.sides import run, side_of
from tests.helpers import inputs


def test_files_under_tests_named_test_or_conftest_are_tests() -> None:
    for path in (
        "tests/helpers.py",
        "pkg/tests/data/x.py",
        "pkg/test_core.py",
        "python/conftest.py",
    ):
        assert side_of(path) == "tests", path


def test_files_under_a_test_folder_are_tests_in_either_language() -> None:
    for path in (
        "pkg/test/x.py",
        "src/__tests__/a.ts",
        "test/oxlint.ts",
        "src/a.spec.ts",
        "src/a.test.tsx",
    ):
        assert side_of(path) == "tests", path


def test_every_other_typescript_file_is_a_source() -> None:
    for path in ("src/testing.ts", "src/contest.ts", "src/index.mjs"):
        assert side_of(path) == "sources", path


def test_every_other_python_file_is_a_source() -> None:
    for path in ("pkg/core.py", "pkg/testing.py", "pkg/core_test_utils.py"):
        assert side_of(path) == "sources", path
    assert side_of("app/main.pyw") == "sources"


def test_rust_tests_rs_files_and_files_under_tests_are_tests() -> None:
    for path in ("src/tests.rs", "src/foo_tests.rs", "tests/a.rs"):
        assert side_of(path) == "tests", path
    for path in ("src/lib.rs", "src/test_core.rs", "src/testsuite.rs"):
        assert side_of(path) == "sources", path


def test_a_file_that_is_not_python_has_no_side() -> None:
    for path in ("tests/data.json", "pyproject.toml", "src/a.spec.css"):
        assert side_of(path) is None, path


def test_sides_names_the_side_of_each_python_file_it_reads() -> None:
    listed = (
        "100644 abc 0\tpkg/core \t\n.py\0"
        "100644 def 0\ttests/test_core.py\0"
        "100644 fed 0\tREADME.md\0"
        "100644 cba 0\tsrc/lib.rs\0"
    )
    (payload,) = run(("listing", "python"), inputs({"listing": listed})).lines
    assert side_records(payload) == (
        ("sources", "pkg/core \t\n.py"),
        ("tests", "tests/test_core.py"),
    )
    assert fields("sides", payload) == (
        b"sources\0pkg/core \t\n.py\0tests\0tests/test_core.py\0"
    )
