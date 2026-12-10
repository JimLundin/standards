from dataclasses import replace
lazy from collections.abc import Mapping, Sequence

from checks.plan import declaration
from checks.plan.keys import Facts, keys
from checks.runtime.keying import config_split
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.results import Ok
lazy from checks.base.sides import Language
lazy from checks.plan.declaration import Check
lazy from checks.runtime.package import Package

from standards_testkit import keyed
from standards_testkit.check_keys import ROOT, Given, snapshot
from standards_testkit.helpers import (
    LANGUAGES,
    exception_document,
    load_command_checks,
)


def facts(
    language: Language = "python",
    *,
    generated: str = "",
    exceptions: str | None = None,
) -> Facts:
    return Facts(
        language=language,
        standards="tree",
        toolchain="uv 0.13.8",
        generated=generated,
        packages=FrozenOrderedDict(),
        exceptions=exception_document(exceptions),
    )


def labelled(
    files: Mapping[str, str], *, declared: Sequence[Check], given: Given
) -> FrozenOrderedDict[str, str]:
    loaded = load_command_checks(
        given.command_checks, language=given.language, packages=FrozenList()
    )
    facts = Facts(
        language=given.language,
        standards=given.standards,
        toolchain=given.toolchain,
        generated=given.generated,
        packages=FrozenOrderedDict(),
        exceptions=exception_document(given.exceptions),
    )
    context = declaration.Context(
        project=ROOT,
        standards="/standards",
        pins=given.pins,
        snapshot=Ok(value=snapshot(files)),
        logs="/logs",
        languages=LANGUAGES,
    )
    return keyed.labelled(
        keys(facts, context=context, declared=declared, command_checks=loaded)
    )


def config_keys(
    package: Package,
    *,
    given: declaration.Context,
    standards: Mapping[str, str],
) -> FrozenOrderedDict[str, str]:
    found, config = config_split(keyed.files(standards), globs=package.config)
    owned = replace(
        facts(), language=package.language, standards=found, config=config
    )
    return keyed.labelled(
        keys(
            owned,
            context=given,
            declared=package.checks(given),
            command_checks=keyed.NO_COMMAND_CHECKS,
        )
    )
