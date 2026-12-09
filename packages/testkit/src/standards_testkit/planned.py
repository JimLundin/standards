from dataclasses import replace
lazy from collections.abc import Mapping, Sequence
lazy from pathlib import Path

from checks.plan import declaration
from checks.plan.keys import Facts, keys
from checks.plan.units import pins_of
from checks.runtime.keying import config_split
from ordered.types import FrozenList, FrozenOrderedDict
lazy from checks.base.sides import Language
lazy from checks.plan.declaration import Unit
lazy from checks.runtime.package import Package

from standards_testkit import gates, keyed
from standards_testkit.helpers import exception_document, load_suites
from standards_testkit.unit_keys import ROOT, Given, snapshot


def facts(language: Language = "python", **given: str) -> Facts:
    return Facts(
        language=language,
        standards="tree",
        toolchain="uv 0.13.8",
        generated=given.get("generated", ""),
        packages=FrozenOrderedDict(),
        exceptions=exception_document(given.get("exceptions")),
    )


def labelled(
    files: Mapping[str, str], declared: Sequence[Unit], given: Given
) -> FrozenOrderedDict[str, str]:
    pins = pins_of(given.pins)
    loaded = load_suites(
        given.suites, given.language, FrozenList(), FrozenList(pins)
    )
    facts = Facts(
        given.language,
        given.standards,
        given.toolchain,
        given.generated,
        FrozenOrderedDict(),
        exception_document(given.exceptions),
    )
    context = declaration.Context(
        ROOT, "/standards", pins, snapshot(files), "/logs"
    )
    return keyed.labelled(keys(facts, context, declared, loaded))


def config_keys(
    package: Package, root: Path, standards: Mapping[str, str]
) -> FrozenOrderedDict[str, str]:
    given = gates.context(root)
    found, config = config_split(keyed.files(standards), package.config)
    owned = replace(
        facts(), language=package.language, standards=found, config=config
    )
    return keyed.labelled(
        keys(owned, given, package.units(given), keyed.NO_SUITES)
    )
