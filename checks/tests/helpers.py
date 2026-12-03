import re
import sys
from dataclasses import dataclass
from pathlib import Path
lazy from collections.abc import Iterable, Mapping

from ordered import FrozenList, FrozenOrderedDict

from checks.base.decoding import decode_json
from checks.base.exceptions import EXCEPTIONS, load
from checks.plan.declaration import Command
from checks.plan.results import UnitResult
from checks.runtime.process import inherited, logged
lazy from checks.base.exceptions import Exceptions, Issue
lazy from checks.base.values import Outcome

# The standards checkout: the nearest folder above holding tools.env, so
# that mutmut's copy of the tests, under checks/mutants/, finds it too.
STANDARDS = next(
    folder
    for folder in Path(__file__).resolve().parents
    if (folder / "tools.env").is_file()
)


@dataclass(frozen=True, slots=True)
class Gated:
    status: int
    units: FrozenList[UnitResult]
    output: str

    def outcome(self, unit: str) -> FrozenList[str]:
        return FrozenList(
            result.status for result in self.units if result.unit == unit
        )

    def log(self, unit: str) -> str:
        (result,) = (found for found in self.units if found.unit == unit)
        return Path(result.log or "").read_text(encoding="utf-8")


def gated(
    language: str,
    project: Path,
    *arguments: str,
    environment: Mapping[str, str] | None = None,
) -> Gated:
    """Runs `checks gate` on the project as a caller would, in a process of
    its own, and reads the result of each unit from its JSON lines."""
    output = project.parent / f"{project.name}.gate"
    status = logged(
        Command(
            FrozenList((
                sys.executable,
                "-m",
                "checks",
                "gate",
                language,
                *arguments,
                str(project),
            )),
            FrozenOrderedDict({**inherited(), **(environment or {})}),
            str(project),
        ),
        str(output),
    )
    text = output.read_text(encoding="utf-8")
    return Gated(
        status,
        FrozenList(
            decode_json(line, UnitResult)
            for line in text.splitlines()
            if line.endswith('"record":"unit"}')
        ),
        text,
    )


def entry(path: str, rule: str, reason: str = "r") -> str:
    return f'[[exception]]\npath = "{path}"\nrule = "{rule}"\nreason = "{reason}"\n'


def excepted(texts: Mapping[str, str]) -> Exceptions:
    return load(texts.get(EXCEPTIONS))


def lines(outcome: Outcome) -> FrozenList[str]:
    return outcome.lines


FIX = "; fix: "
ESCAPE = re.compile(r"exception")
ALTERNATIVE = re.compile(r"\bor\b")


def assert_names_the_fix(message: str) -> None:
    wrong, separator, change = message.partition(FIX)
    assert wrong.strip(), message
    assert separator, message
    assert change.strip(), message
    assert "exceptions.toml" not in wrong, message
    escape = ESCAPE.search(change)
    if escape is not None:
        assert ALTERNATIVE.search(change[: escape.start()]), message


def assert_each_names_the_fix(issues: Iterable[Issue]) -> None:
    for issue in issues:
        assert_names_the_fix(issue.message)


def assert_lines_name_the_fix(found: Iterable[str]) -> None:
    for line in found:
        assert_names_the_fix(line)


def assert_findings_name_the_fix(outcome: Outcome) -> None:
    assert_lines_name_the_fix(outcome.lines[:-1] if outcome.status else ())
