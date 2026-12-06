from checks.base.exceptions import Issue
from checks.rules.repository.drift import extra, intensity, present

FIX = ", or, if it can't apply, a `drift:{}` exception with its reason"


def drifted(path: str, rule: str, problem: str, fix: str) -> Issue:
    return Issue(
        path, f"{problem}; fix: {fix}{FIX.format(rule)}", f"drift:{rule}"
    )


def test_extra_names_each_item_the_standard_lacks() -> None:
    assert tuple(extra("p.toml", "select", ("A", "B"), ("A",))) == (
        drifted(
            "p.toml", "select:B", "select adds `B`", "remove `B` from select"
        ),
    )


def test_present_names_each_set_key_that_hides_code() -> None:
    data = {"exclude": ["x"], "ignore": [], "other": True}
    assert tuple(present("p.toml", data, ("exclude", "ignore"), "lint")) == (
        drifted(
            "p.toml",
            "lint.exclude",
            "lint.exclude hides code from checks",
            "remove lint.exclude",
        ),
    )


def test_intensity_names_each_setting_below_the_standard() -> None:
    found = intensity(
        "p.toml",
        "profile",
        "max_examples",
        {"ci": 100, "dev": 10},
        {"ci": 99, "dev": 10},
    )
    assert tuple(found) == (
        drifted(
            "p.toml",
            "profile.ci",
            "profile `ci` runs fewer than 100 cases",
            "set its max_examples to at least 100",
        ),
    )
