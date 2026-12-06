import json
lazy from collections.abc import Mapping, Sequence

import pytest
from checks.base.values import Finding as Reported
from checks.base.values import Outcome
from checks.runtime.decoder import decode_json
from ordered.types import FrozenOrderedDict
from standards_testkit.helpers import entry, excepted, lines, load
lazy from checks.base.exceptions import Exceptions

from standards_python.rules.mutmut import (
    MutmutMetadata,
    MutmutResult,
    MutmutRun,
    judge_mutmut,
    mutant_names,
    mutant_patterns,
    mutmut_outcome,
    mutmut_results,
    status_of,
)

KEY = "app.core.x_f__mutmut_1"


def mutmut_run(log: str, texts: Mapping[str, str]) -> MutmutRun:
    return MutmutRun(
        log,
        FrozenOrderedDict(
            (path, decode_json(text, MutmutMetadata))
            for path, text in texts.items()
        ),
    )


def filter_mutmut(
    ran: MutmutRun, paths: Sequence[str], exceptions: Exceptions
) -> Outcome:
    return mutmut_outcome(judge_mutmut(ran, paths, exceptions))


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


def test_filter_mutmut_drops_excepted_modules() -> None:
    texts = {
        "exceptions.toml": entry("src/app/shell.py", "mutation")
        + entry("app/cli/__init__.py", "mutation")
    }
    paths = ("src/app/shell.py", "app/cli/__init__.py", "src/app/core.py")
    metadata = {
        f"mutants/{path}.meta": json.dumps({"exit_code_by_key": {key: 0}})
        for path, key in zip(
            paths,
            (
                "app.shell.x__mutmut_1",
                "app.cli.y__mutmut_2",
                "app.core.z__mutmut_3",
            ),
            strict=True,
        )
    }
    outcome = filter_mutmut(mutmut_run("", metadata), paths, excepted(texts))
    assert lines(outcome) == ("app.core.z__mutmut_3: survived",)
    assert outcome.findings == (
        Reported(
            "mutation", "app.core.z__mutmut_3: survived", "src/app/core.py"
        ),
    )


def test_mutmut_results_come_from_the_exit_codes_mutmut_recorded() -> None:
    path = "src/app/core.py"
    codes = {
        "app.core.x_f__mutmut_1": 0,
        "app.core.x_f__mutmut_2": 1,
        "app.core.x_f__mutmut_3": 3,
        "app.core.x_f__mutmut_4": None,
        "app.core.x_f__mutmut_5": 36,
        "app.core.x_f__mutmut_6": 99,
    }
    metadata = {f"mutants/{path}.meta": json.dumps({"exit_code_by_key": codes})}
    outcome = filter_mutmut(mutmut_run("", metadata), (path,), load(None))
    assert lines(outcome) == (
        "app.core.x_f__mutmut_1: survived",
        "app.core.x_f__mutmut_4: not checked",
        "app.core.x_f__mutmut_5: timeout",
        "app.core.x_f__mutmut_6: suspicious",
    )


def test_mutmut_findings_name_the_file_mutmut_mutated() -> None:
    path = "pkg/main.py"
    texts = {
        f"mutants/{path}.meta": '{"exit_code_by_key": {"pkg.main.x__mutmut_1": 0}}'
    }
    outcome = filter_mutmut(mutmut_run("", texts), (path,), load(None))
    assert outcome.findings == (
        Reported("mutation", "pkg.main.x__mutmut_1: survived", path),
    )


def test_mutmut_reports_stale_entries_only_for_completed_mutation_files() -> (
    None
):
    path = "pkg/main.py"
    texts = {
        "exceptions.toml": (
            entry(path, "mutation")
            + entry("pkg/*.py", "mutation")
            + entry("pkg/skipped.py", "mutation")
        )
    }
    paths = (path, "pkg/skipped.py")

    def mutated(code: int | None) -> Outcome:
        meta = json.dumps({"exit_code_by_key": {"pkg.main.x__mutmut_1": code}})
        found = {**texts, f"mutants/{path}.meta": meta}
        return filter_mutmut(mutmut_run("", found), paths, excepted(found))

    assert mutated(0).lines == ()
    stale = mutated(1)
    (line,) = stale.lines
    assert line.startswith(f"exceptions.toml ({path}, mutation):")
    assert stale.findings == (Reported("mutation", line, "exceptions.toml"),)
    assert mutated(None).lines == ()


@pytest.mark.parametrize(
    ("module", "name"),
    [
        ("src/app/core.py", "app.core.x"),
        ("app/core.py", "app.core.x"),
        ("src/app/__init__.py", "app.x"),
        ("tool.pyw", "tool.x"),
    ],
)
def test_a_modules_mutants_are_named_by_its_dotted_path(
    module: str, name: str
) -> None:
    assert mutant_names(module) == (f"{name}_", f"{name}\u01c1")
    assert mutant_patterns((module,)) == (f"{name}_*", f"{name}\u01c1*")


def test_a_file_mutmut_could_not_parse_reports_no_stale_entry() -> None:
    path = "pkg/main.py"
    texts = {
        "exceptions.toml": entry(path, "mutation"),
        f"mutants/{path}.meta": json.dumps({
            "exit_code_by_key": {"pkg.main.x__mutmut_1": 1}
        }),
    }
    log = f"Unsupported syntax in {path} (match statement)"
    outcome = filter_mutmut(mutmut_run(log, texts), (path,), excepted(texts))
    assert outcome.lines == ()
