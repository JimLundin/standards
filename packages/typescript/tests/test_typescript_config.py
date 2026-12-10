from typing import Final

import pytest
from checks.base.schema import InvalidInputError, JsonValue, Malformed
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.results import Err, Ok

from standards_typescript.rules.typescript_config import (
    OxlintConfig,
    OxlintInspection,
    OxlintOverride,
    Severity,
    UnknownSeverity,
    oxlint_config_of,
    oxlint_inspection_of,
    rule_severity,
    severity,
)


@pytest.mark.parametrize(
    ("value", "level"),
    FrozenList((
        ("off", "off"),
        ("allow", "allow"),
        ("warn", "warn"),
        ("error", "error"),
        ("deny", "deny"),
        (0, "off"),
        (1, "warn"),
        (2, "deny"),
        (3, None),
        (-1, None),
        (True, None),
        (False, None),
        (2.0, None),
        ("on", None),
        ("Error", None),
        (None, None),
        (FrozenList(("error",)), None),
    )),
)
def test_a_setting_names_an_oxlint_severity_by_word_or_number(
    value: JsonValue, level: Severity | None
) -> None:
    assert severity(value) == level


def test_a_rule_s_severity_leads_its_options() -> None:
    assert rule_severity(["error", FrozenOrderedDict({"max": 1})]) == "error"
    assert rule_severity([2]) == "deny"
    assert rule_severity(FrozenList()) is None
    assert rule_severity("warn") == "warn"
    assert rule_severity(FrozenOrderedDict({"level": "warn"})) is None


def rules(**settings: JsonValue) -> FrozenOrderedDict[str, JsonValue]:
    return FrozenOrderedDict(settings)


CONFIG: Final = OxlintConfig(
    categories=rules(correctness="error", style=0),
    rules=rules(eqeqeq=FrozenList(("deny", "smart"))),
    overrides=(
        OxlintOverride(files=("a.ts",), rules=rules(semi="warn")),
        OxlintOverride(files=("b.ts",), rules=rules(quotes=1)),
    ),
)


def test_a_config_with_known_severities_is_accepted() -> None:
    assert oxlint_config_of(CONFIG, path=".oxlintrc.json") == Ok(value=CONFIG)


@pytest.mark.parametrize(
    ("config", "message"),
    FrozenList((
        (
            OxlintConfig(categories=rules(correctness="error", style="loud")),
            "categories.style has unknown Oxlint severity in 'loud'",
        ),
        (
            OxlintConfig(rules=rules(eqeqeq="warn", semi=FrozenList(("on",)))),
            "rules.semi has unknown Oxlint severity in FrozenList(('on',))",
        ),
        (
            OxlintConfig(
                overrides=(
                    OxlintOverride(rules=rules(semi="warn")),
                    OxlintOverride(rules=rules(quotes="warn", eqeqeq=7)),
                )
            ),
            "overrides[1].rules.eqeqeq has unknown Oxlint severity in 7",
        ),
    )),
)
def test_an_unknown_severity_is_refused_naming_where_it_is_set(
    config: OxlintConfig, message: str
) -> None:
    found = oxlint_config_of(config, path=".oxlintrc.json")
    assert isinstance(found, Err)
    assert found.error.message == f".oxlintrc.json: {message}"


def test_an_unreadable_config_is_refused() -> None:
    with pytest.raises(InvalidInputError, match=r"^bad$"):
        _ = oxlint_config_of(Malformed(message="bad"), path=".oxlintrc.json")
    with pytest.raises(InvalidInputError, match=r"^bad$"):
        _ = oxlint_inspection_of(
            Malformed(message="bad"), path="p.json", standard_path="s.json"
        )


LOUD: Final = OxlintConfig(categories=rules(style="loud"))


@pytest.mark.parametrize(
    ("inspection", "path"),
    FrozenList((
        (
            OxlintInspection(extends_standard=True, project=(CONFIG, LOUD)),
            "p.json",
        ),
        (
            OxlintInspection(extends_standard=True, standard=(CONFIG, LOUD)),
            "s.json",
        ),
    )),
)
def test_an_inspection_names_the_config_with_the_unknown_severity(
    inspection: OxlintInspection, path: str
) -> None:
    assert oxlint_inspection_of(
        inspection, path="p.json", standard_path="s.json"
    ) == Err(
        error=UnknownSeverity(
            path=path, setting="categories.style", shown="'loud'"
        )
    )


def test_an_inspection_with_known_severities_is_accepted() -> None:
    inspection = OxlintInspection(
        extends_standard=True, project=(CONFIG,), standard=(CONFIG,)
    )
    assert oxlint_inspection_of(
        inspection, path="p.json", standard_path="s.json"
    ) == Ok(value=inspection)
