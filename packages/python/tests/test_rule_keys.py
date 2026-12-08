from dataclasses import replace
lazy from collections.abc import Mapping

from checks.base.imports import Module, source
from checks.plan import units
from checks.plan.keys import keys
from checks.runtime.keying import RUNNER
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet
from standards_testkit.helpers import STANDARDS
from standards_testkit.keyed import NO_SUITES, context, labelled
from standards_testkit.planned import facts
from standards_testkit.unit_keys import changed_keys

from standards_python.gates.python import RULES, Sides, rule_unit

FOLDERS = ("checks", "packages/python")
IMMUTABILITY = "packages/python/src/standards_python/rules/immutability.py"
STRUCTURE = "packages/python/src/standards_python/rules/structure.py"
GATE = "packages/python/src/standards_python/gates/python.py"
SOURCED = "packages/python/src/standards_python/gates/sourced.py"
FILES = FrozenOrderedDict({"src/tally/core.py": "a1"})
CHECKED = ("immutability", "structure")
CHECKED_KEYS = ("immutability .", "structure .")


def modules() -> FrozenList[Module]:
    return FrozenList(
        Module(
            path.relative_to(STANDARDS).as_posix(),
            source(path.relative_to(STANDARDS / folder).as_posix()),
            path.read_text(),
        )
        for folder in FOLDERS
        for path in sorted((STANDARDS / folder / "src").rglob("*.py"))
    )


def rule_keys(edited: str = "") -> Mapping[str, str]:
    code = units.code(
        FrozenOrderedDict(
            (module, "edited" if module.path == edited else module.path)
            for module in modules()
        ),
        FrozenList(),
        FrozenOrderedSet(),
        (RUNNER,),
    )
    found = Sides(FrozenList(FILES), FrozenList(FILES), FrozenList())
    declared = FrozenList(
        rule_unit(check, row, found)
        for check, row in RULES.items()
        if check in CHECKED
    )
    return labelled(
        keys(replace(facts(), code=code), context(FILES), declared, NO_SUITES)
    )


def test_an_edit_to_a_rule_module_changes_only_that_rule_s_keys() -> None:
    before = rule_keys()
    assert changed_keys(before, rule_keys(IMMUTABILITY)) == ("immutability .",)
    assert changed_keys(before, rule_keys(STRUCTURE)) == ("structure .",)


def test_a_rule_s_key_holds_its_adapter_and_not_the_gate() -> None:
    before = rule_keys()
    assert rule_keys(GATE) == before
    assert changed_keys(before, rule_keys(SOURCED)) == CHECKED_KEYS
