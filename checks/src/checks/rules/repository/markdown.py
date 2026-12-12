from pathlib import PurePosixPath
from typing import Final
lazy from collections.abc import Mapping

from std.collections import FrozenList, FrozenOrderedDict

from checks.base.exceptions import MARKDOWN
from checks.base.stale import reported
from checks.base.values import Finding
from checks.rules.docs.doc_links import is_markdown
lazy from checks.base.values import Outcome

BUDGETS: Final = FrozenOrderedDict[str, int]((
    ("AGENTS.md", 15),
    ("CLAUDE.md", 15),
    ("README.md", 20),
    ("PRINCIPLES.md", 30),
    ("GLOSSARY.md", 40),
))
SKILLS: Final = PurePosixPath(".agents/skills")
FIX: Final = "fix: put behaviour in tests, names or types, and research in a research issue"


def over(text: str, *, budget: int) -> str | None:
    lines = len(text.splitlines())
    if lines > budget:
        return f"has {lines} lines, over its budget of {budget}; {FIX}"
    return None


def in_skill(path: str) -> bool:
    return PurePosixPath(path).parent.parent == SKILLS


def problem(path: str, *, text: str) -> str | None:
    if in_skill(path):
        return None
    name = PurePosixPath(path).name
    for allowed, budget in BUDGETS.items():
        if allowed == name:
            return over(text, budget=budget)
    return (
        f"is Markdown, which only {', '.join(BUDGETS)} may be,"
        f" besides a skill's files in .agents/skills/<name>/; {FIX}"
    )


def budgeted(texts: Mapping[str, str]) -> Outcome:
    return reported(
        FrozenList(
            Finding(rule=MARKDOWN, message=found, path=PurePosixPath(path))
            for path, text in texts.items()
            if is_markdown(PurePosixPath(path))
            and (found := problem(path, text=text)) is not None
        )
    )
