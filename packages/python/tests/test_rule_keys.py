from dataclasses import replace
from pathlib import Path
from typing import Final
lazy from collections.abc import Mapping

from checks.base.imports import Module, source
from checks.plan import digests
from checks.plan.keys import keys
from checks.runtime.keying import RUNNER
from standards_testkit import shells
from standards_testkit.check_keys import changed_keys
from standards_testkit.helpers import STANDARDS
from standards_testkit.keyed import NO_COMMAND_CHECKS, context, files, labelled
from standards_testkit.planned import config_keys, facts
from standards_testkit.worktrees import repository, tracked, write
from std.collections import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from standards_python.languages.python import (
    LANGUAGE,
    PACKAGE,
    RULES,
    Sides,
    rule_check,
)
from standards_python.languages.workspace import python_inputs

FOLDERS: Final = ("checks", "packages/python")
IMMUTABILITY: Final = (
    "packages/python/src/standards_python/rules/immutability.py"
)
STRUCTURE: Final = "packages/python/src/standards_python/rules/structure.py"
PYTHON_LANGUAGE: Final = (
    "packages/python/src/standards_python/languages/python.py"
)
SOURCED: Final = "packages/python/src/standards_python/languages/sourced.py"
FILES: Final = FrozenOrderedDict({"src/tally/core.py": "a1"})
CHECKED: Final = ("immutability", "structure")
CHECKED_KEYS: Final = ("immutability .", "structure .")


def modules() -> FrozenList[Module]:
    return FrozenList(
        Module(
            path=path.relative_to(STANDARDS).as_posix(),
            origin=source(path.relative_to(STANDARDS / folder).as_posix()),
            text=path.read_text(),
        )
        for folder in FOLDERS
        for path in sorted((STANDARDS / folder / "src").rglob("*.py"))
    )


def rule_keys(edited: str = "") -> Mapping[str, str]:
    code = digests.code(
        FrozenOrderedDict(
            (module, "edited" if module.path == edited else module.path)
            for module in modules()
        ),
        project=FrozenList(),
        tests=FrozenOrderedSet(),
        always=(RUNNER,),
    )
    found = Sides(sources=FrozenList(FILES), tests=FrozenList())
    declared = FrozenList(
        rule_check(check, row=row, found=found)
        for check, row in RULES.items()
        if check in CHECKED
    )
    return labelled(
        keys(
            replace(facts(), code=code),
            context=context(FILES),
            declared=declared,
            command_checks=NO_COMMAND_CHECKS,
        )
    )


def test_an_edit_to_a_rule_module_changes_only_that_rule_s_keys() -> None:
    before = rule_keys()
    assert changed_keys(before, after=rule_keys(IMMUTABILITY)) == (
        "immutability .",
    )
    assert changed_keys(before, after=rule_keys(STRUCTURE)) == ("structure .",)


def test_a_rule_s_key_holds_its_adapter_and_not_the_language() -> None:
    before = rule_keys()
    assert rule_keys(PYTHON_LANGUAGE) == before
    assert changed_keys(before, after=rule_keys(SOURCED)) == CHECKED_KEYS


def test_purity_and_unused_read_the_python_files_manifest_and_exceptions() -> (
    None
):
    read = FrozenOrderedDict({
        "src/tally/core.py": "a1",
        "src/tally/shell.pyw": "a2",
        "pyproject.toml": "a3",
        "exceptions.toml": "a4",
    })
    unread = FrozenOrderedDict({
        "rules/new.yml": "b1",
        "docs/pyproject.toml": "b2",
    })
    before = python_inputs(context(FrozenOrderedDict({**read, **unread})))
    assert before == digests.fingerprint(files(read))
    assert (
        python_inputs(
            context(FrozenOrderedDict({**read, "rules/new.yml": "b3"}))
        )
        == before
    )
    assert (
        python_inputs(
            context(FrozenOrderedDict({**read, "pyproject.toml": "a5"}))
        )
        != before
    )


def project(tmp_path: Path) -> Path:
    root = repository(tmp_path)
    write(
        root,
        files=FrozenOrderedDict({
            "pyproject.toml": "[project]\n",
            "src/tally/core.py": "",
        }),
    )
    tracked(root)
    return root


def home(*names: str) -> FrozenOrderedDict[str, str]:
    rules = f"{PACKAGE}/config/rules"
    return FrozenOrderedDict({
        "checks/pyproject.toml": "c1",
        f"{PACKAGE}/config/pyproject.toml": "c2",
        f"{rules}/sgconfig.yml": "c3",
        **{f"{rules}/rules/{name}.yml": f"{name}1" for name in names},
        **{f"{rules}/tests/{name}-test.yml": f"{name}2" for name in names},
    })


def test_a_rule_added_at_home_keys_only_the_checks_that_read_rules(
    tmp_path: Path,
) -> None:
    given = shells.context(project(tmp_path))
    merged = config_keys(
        LANGUAGE, given=given, standards=home("bool", "alpha", "beta")
    )
    for branch in (home("bool"), home("bool", "alpha"), home("bool", "beta")):
        assert changed_keys(
            config_keys(LANGUAGE, given=given, standards=branch), after=merged
        ) == ("exceptions .", "rules .")


def test_the_ruff_profile_keys_the_checks_that_read_it(tmp_path: Path) -> None:
    given = shells.context(project(tmp_path))
    before = home("bool")
    profile = FrozenOrderedDict({
        **before,
        f"{PACKAGE}/config/pyproject.toml": "c4",
    })
    assert changed_keys(
        config_keys(LANGUAGE, given=given, standards=before),
        after=config_keys(LANGUAGE, given=given, standards=profile),
    ) == ("exceptions .", "format .", "lint .")
