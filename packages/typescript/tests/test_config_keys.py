from pathlib import Path
from typing import Final

from standards_runtime.collections import FrozenOrderedDict
from standards_testkit.gates import context as context_of
from standards_testkit.planned import config_keys
from standards_testkit.unit_keys import changed_keys
from standards_testkit.worktrees import repository, tracked, write

from standards_typescript.gates.typescript import LANGUAGE

RULES: Final = "packages/typescript/config/rules"


def home(*names: str) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict({
        "checks/pyproject.toml": "c1",
        "packages/typescript/config/oxlint.config.ts": "c2",
        f"{RULES}/sgconfig.yml": "c3",
        **{f"{RULES}/rules/{name}.yml": f"{name}1" for name in names},
        **{f"{RULES}/tests/{name}-test.yml": f"{name}2" for name in names},
    })


def test_a_rule_added_at_home_keys_only_the_checks_that_read_rules(
    tmp_path: Path,
) -> None:
    root = repository(tmp_path)
    write(
        root,
        files=FrozenOrderedDict({"package.json": "{}\n", "src/app.ts": ""}),
    )
    tracked(root)
    given = context_of(root)
    merged = config_keys(
        LANGUAGE, given=given, standards=home("throw", "alpha", "beta")
    )
    for branch in (
        home("throw"),
        home("throw", "alpha"),
        home("throw", "beta"),
    ):
        assert changed_keys(
            config_keys(LANGUAGE, given=given, standards=branch), after=merged
        ) == ("exceptions .", "rules .")
