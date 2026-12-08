lazy from collections.abc import Sequence

import pytest
from ordered.types import FrozenList
from standards_testkit.fixes import assert_lines_name_the_fix
from standards_testkit.helpers import load_suites

from checks.plan.suites import (
    Suite,
    Suites,
    Trigger,
    active,
    argv,
    line,
    nameable,
    owned_by_suites,
)

PACKAGES = ("proto", "client", "app")
PINNED = ("NODE", "DX")
CONDUCTOR = """
[[suite]]
name = "ip-scrub"
command = ["tools/scrub.sh", "--check"]
[[suite.when]]
tier = "commit"
paths = ["docs/**/*.txt", "tools/scrub-ips.py"]

[[suite]]
name = "wasm-clippy"
command = ["tools/wasm-clippy.sh"]
[[suite.when]]
tier = "commit"
packages = ["proto", "app"]

[[suite]]
name = "browser"
command = ["tools/e2e-browser.sh"]
[[suite.when]]
tier = "release"
[[suite.when]]
tier = "step"
paths = ["crates/app/**", "crates/proto/**"]
"""


def load(
    text: str | None,
    language: str,
    packages: Sequence[str] | None,
    pinned: Sequence[str] = (),
) -> Suites:
    loaded = load_suites(text, language, packages, pinned)
    assert_lines_name_the_fix(loaded.problems)
    return loaded


def names(suites: Sequence[Suite]) -> FrozenList[str]:
    return FrozenList(suite.name for suite in suites)


def test_load_parses_suites_in_order() -> None:
    loaded = load(CONDUCTOR, "rust", PACKAGES)
    assert loaded.problems == ()
    suite, *_ = loaded.entries
    assert suite == Suite(
        "ip-scrub",
        FrozenList(("tools/scrub.sh", "--check")),
        FrozenList((
            Trigger(
                "commit", FrozenList(("docs/**/*.txt", "tools/scrub-ips.py"))
            ),
        )),
    )
    _, suite, *_ = loaded.entries
    assert suite.triggers == (
        Trigger("commit", packages=FrozenList(("proto", "app"))),
    )
    assert names(loaded.entries) == ("ip-scrub", "wasm-clippy", "browser")


def test_load_without_a_file_has_no_suites() -> None:
    loaded = load(None, "python", ())
    assert loaded.entries == ()
    assert loaded.problems == ()


def test_load_reports_invalid_toml() -> None:
    loaded = load("[[suite]\n", "rust", ())
    (problem,) = loaded.problems
    assert problem.startswith("checks.toml: ")
    assert loaded.entries == ()


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        (
            "[other]\n",
            "checks.toml: unknown table `other`; fix: remove it, or make it a [[suite]]",
        ),
        (
            '[[suite]]\nname = "a"\ncommand = ["b"]\nextra = 1\n',
            "checks.toml: suite 1 has unknown keys: extra; fix: remove them, keeping `name`, `command`, `tools`, `owns`, `reads`, `when`",
        ),
        (
            '[[suite]]\nname = "a"\ncommand = ["b"]\nowns = ""\n[[suite.when]]\ntier = "step"\n',
            'checks.toml: suite 1 owns must be a list of strings; fix: write it as a list of non-empty strings, such as `owns = ["web/**"]`',
        ),
        (
            '[[suite]]\nname = "a"\ncommand = ["b"]\nreads = [""]\n[[suite.when]]\ntier = "step"\n',
            'checks.toml: suite 1 reads must be a list of strings; fix: write it as a list of non-empty strings, such as `reads = ["shared/**"]`',
        ),
        (
            '[[suite]]\nname = "A b"\ncommand = ["b"]\n[[suite.when]]\ntier = "step"\n',
            'checks.toml: suite 1 has no name of lowercase letters, digits and -; fix: set `name`, such as `name = "ip-scrub"`',
        ),
        (
            '[[suite]]\nname = "a"\ncommand = "b --check"\n[[suite.when]]\ntier = "step"\n',
            'checks.toml: suite 1 has no command; fix: set `command` to the list of arguments that runs the suite, such as `command = ["tools/scrub", "--check"]`',
        ),
        (
            '[[suite]]\nname = "a"\ncommand = []\n[[suite.when]]\ntier = "step"\n',
            'checks.toml: suite 1 has no command; fix: set `command` to the list of arguments that runs the suite, such as `command = ["tools/scrub", "--check"]`',
        ),
        (
            '[[suite]]\nname = "a"\ncommand = ["b", ""]\n[[suite.when]]\ntier = "step"\n',
            'checks.toml: suite 1 has no command; fix: set `command` to the list of arguments that runs the suite, such as `command = ["tools/scrub", "--check"]`',
        ),
        (
            '[[suite]]\nname = "a"\ncommand = ["b", "c\\td"]\n[[suite.when]]\ntier = "step"\n',
            "checks.toml: suite 1 command holds a line break or a tab; fix: write each argument on one line without tabs, or move it into a script",
        ),
        (
            '[[suite]]\nname = "a"\ncommand = ["b\\nc"]\n[[suite.when]]\ntier = "step"\n',
            "checks.toml: suite 1 command holds a line break or a tab; fix: write each argument on one line without tabs, or move it into a script",
        ),
        (
            '[[suite]]\nname = "a"\ncommand = ["b"]\n',
            "checks.toml: suite 1 has no [[suite.when]]; fix: add a [[suite.when]] with a `tier` of `commit` or `step` or `release`",
        ),
        (
            '[[suite]]\nname = "a"\ncommand = ["b"]\n[[suite.when]]\ntier = "fast"\n',
            "checks.toml: suite 1 when 1 has no valid tier; fix: set `tier` to `commit` or `step` or `release`",
        ),
        (
            '[[suite]]\nname = "a"\ncommand = ["b"]\n[[suite.when]]\ntier = "step"\nwhy = 1\n',
            "checks.toml: suite 1 when 1 has unknown keys: why; fix: remove them, keeping `tier`, `paths`, `packages`",
        ),
        (
            '[[suite]]\nname = "a"\ncommand = ["b"]\n[[suite.when]]\ntier = "step"\npaths = "x"\n',
            'checks.toml: suite 1 when 1 paths must be a list of strings; fix: write it as a list of non-empty strings, such as `paths = ["x"]`',
        ),
        (
            '[[suite]]\nname = "a"\ncommand = ["b"]\n[[suite.when]]\ntier = "step"\npaths = [""]\n',
            'checks.toml: suite 1 when 1 paths must be a list of strings; fix: write it as a list of non-empty strings, such as `paths = ["x"]`',
        ),
        (
            '[[suite]]\nname = "a"\ncommand = ["b"]\n[[suite.when]]\ntier = "step"\npackages = "proto"\n',
            'checks.toml: suite 1 when 1 packages must be a list of strings; fix: write it as a list of non-empty strings, such as `packages = ["x"]`',
        ),
        (
            '[[suite]]\nname = "a"\ncommand = ["b"]\n[[suite.when]]\ntier = "step"\npackages = ["ghost"]\n',
            "checks.toml: suite 1 when 1 names no workspace package `ghost`; fix: name a package of the workspace, or remove `ghost`",
        ),
        (
            '[[suite]]\nname = "a"\ncommand = ["b"]\ntools = "NODE"\n[[suite.when]]\ntier = "step"\n',
            'checks.toml: suite 1 tools must be a list of strings; fix: write it as a list of non-empty strings, such as `tools = ["NODE"]`',
        ),
        (
            '[[suite]]\nname = "a"\ncommand = ["b"]\ntools = ["NODE", "GHOST"]\n[[suite.when]]\ntier = "step"\n',
            "checks.toml: suite 1 names no pinned tool `GHOST`; fix: pin `GHOST` in tools.env, or remove it from `tools`",
        ),
    ],
)
def test_load_reports_each_problem(text: str, problem: str) -> None:
    loaded = load(text, "rust", PACKAGES, PINNED)
    assert loaded.problems == (problem,)
    assert loaded.entries == ()


def test_packages_are_only_for_a_language_that_declares_them() -> None:
    text = '[[suite]]\nname = "a"\ncommand = ["b"]\n[[suite.when]]\ntier = "step"\npackages = ["proto"]\n'
    assert load(text, "python", None).problems == (
        "checks.toml: suite 1 when 1 packages name workspace packages, which a python project has none of; fix: name the files in `paths` instead",
    )


def test_repeated_names_are_reported_and_the_first_kept() -> None:
    suite = '[[suite]]\nname = "a"\ncommand = ["{}"]\n[[suite.when]]\ntier = "step"\n'
    loaded = load(suite.format("first") + suite.format("second"), "rust", ())
    assert loaded.problems == (
        "checks.toml: suite 2 repeats the name `a`; fix: give each suite its own name",
    )
    assert names(loaded.entries) == ("a",)
    suite, *_ = loaded.entries
    assert suite.command == ("first",)


def test_a_suite_is_active_from_the_tier_of_a_trigger() -> None:
    ip_scrub, wasm, browser = load(CONDUCTOR, "rust", PACKAGES).entries
    assert active(ip_scrub, "commit") == ip_scrub.triggers
    assert active(wasm, "release") == wasm.triggers
    assert active(browser, "commit") == ()
    assert active(browser, "step") == (
        Trigger("step", FrozenList(("crates/app/**", "crates/proto/**"))),
    )
    assert active(browser, "release") == browser.triggers


def test_every_problem_of_a_suite_is_reported() -> None:
    text = (
        '[other]\n[[suite]]\nname = "A"\ncommand = []\nwhy = 1\nhow = 2\n'
        '[[suite]]\nname = "B"\ncommand = []\n'
        '[[suite]]\nname = "a"\ncommand = ["b"]\n[[suite.when]]\ntier = "x"\n'
        'paths = "p"\npackages = ["proto"]\n'
        '[[suite.when]]\ntier = "step"\npackages = ["ghost", "proto", "spirit"]\n'
    )
    assert load(text, "rust", PACKAGES).problems == (
        "checks.toml: unknown table `other`; fix: remove it, or make it a [[suite]]",
        "checks.toml: suite 1 has unknown keys: how, why; fix: remove them, keeping `name`, `command`, `tools`, `owns`, `reads`, `when`",
        'checks.toml: suite 2 has no name of lowercase letters, digits and -; fix: set `name`, such as `name = "ip-scrub"`',
        'checks.toml: suite 2 has no command; fix: set `command` to the list of arguments that runs the suite, such as `command = ["tools/scrub", "--check"]`',
        "checks.toml: suite 2 has no [[suite.when]]; fix: add a [[suite.when]] with a `tier` of `commit` or `step` or `release`",
        "checks.toml: suite 3 when 1 has no valid tier; fix: set `tier` to `commit` or `step` or `release`",
        'checks.toml: suite 3 when 1 paths must be a list of strings; fix: write it as a list of non-empty strings, such as `paths = ["x"]`',
        "checks.toml: suite 3 when 2 names no workspace package `ghost`; fix: name a package of the workspace, or remove `ghost`",
        "checks.toml: suite 3 when 2 names no workspace package `spirit`; fix: name a package of the workspace, or remove `spirit`",
    )
    rust_only = '[[suite]]\nname = "a"\ncommand = ["b"]\n[[suite.when]]\ntier = "x"\npaths = "p"\npackages = ["proto"]\n'
    assert load(rust_only, "python", None).problems == (
        "checks.toml: suite 1 when 1 has no valid tier; fix: set `tier` to `commit` or `step` or `release`",
        'checks.toml: suite 1 when 1 paths must be a list of strings; fix: write it as a list of non-empty strings, such as `paths = ["x"]`',
        "checks.toml: suite 1 when 1 packages name workspace packages, which a python project has none of; fix: name the files in `paths` instead",
    )


def test_a_repeated_name_is_found_among_all_earlier_suites() -> None:
    suite = '[[suite]]\nname = "{}"\ncommand = ["{}"]\n[[suite.when]]\ntier = "step"\n'
    text = (
        suite.format("a", "b") + suite.format("c", "d") + suite.format("a", "")
    )
    assert load(text, "rust", ()).problems == (
        'checks.toml: suite 3 has no command; fix: set `command` to the list of arguments that runs the suite, such as `command = ["tools/scrub", "--check"]`',
        "checks.toml: suite 3 repeats the name `a`; fix: give each suite its own name",
    )


def test_a_suite_names_the_pinned_tools_it_runs() -> None:
    text = '[[suite]]\nname = "a"\ncommand = ["b"]\ntools = ["DX", "NODE"]\n[[suite.when]]\ntier = "step"\n'
    loaded = load(text, "rust", PACKAGES, PINNED)
    assert loaded.problems == ()
    suite, *_ = loaded.entries
    assert suite.tools == ("DX", "NODE")
    suite, *_ = load(CONDUCTOR, "rust", PACKAGES).entries
    assert suite.tools == ()


PINNING = """\
[[suite]]
name = "a"
command = ["fetch", "--from", "dx==$DX", "$NODE$DX", "$1 $dx $OTHER", "a b"]
tools = ["DX", "NODE"]
[[suite.when]]
tier = "step"
"""


def test_a_command_takes_the_pins_its_arguments_name() -> None:
    loaded = load(PINNING, "rust", PACKAGES, PINNED)
    assert loaded.problems == ()
    (suite,) = loaded.entries
    pins = {"DX": "0.7.10", "NODE": "26.13.1", "OTHER": "1"}
    assert argv(suite, pins) == (
        "fetch",
        "--from",
        "dx==0.7.10",
        "26.13.10.7.10",
        "$1 $dx $OTHER",
        "a b",
    )
    assert suite.command[2:4] == ("dx==$DX", "$NODE$DX")


def test_a_command_is_keyed_as_the_line_a_shell_would_read() -> None:
    (suite,) = load(PINNING, "rust", PACKAGES, PINNED).entries
    assert (
        line(suite) == "fetch --from 'dx==$DX' '$NODE$DX' '$1 $dx $OTHER' 'a b'"
    )
    scrub, *_ = load(CONDUCTOR, "rust", PACKAGES).entries
    assert line(scrub) == "tools/scrub.sh --check"


def test_packages_are_nameable_only_where_suites_name_them() -> None:
    assert nameable(("proto", "app"), named=True) == ("proto", "app")
    assert nameable(("proto", "app"), named=False) is None


OWNING = """
[[suite]]
name = "browser"
command = ["tools/e2e.sh"]
owns = ["web/**", "crates/app/web/**"]
[[suite.when]]
tier = "step"

[[suite]]
name = "scrub"
command = ["tools/scrub.py"]
owns = ["fixtures/**"]
[[suite.when]]
tier = "commit"
"""


def test_the_suites_own_the_globs_each_declares() -> None:
    loaded = load(OWNING, "python", None)
    browser, scrub = loaded.entries
    assert browser.owns == ("web/**", "crates/app/web/**")
    assert scrub.owns == ("fixtures/**",)
    assert owned_by_suites(loaded) == (
        "web/**",
        "crates/app/web/**",
        "fixtures/**",
    )


def test_suites_with_problems_own_nothing() -> None:
    loaded = load_suites(f"{OWNING}[other]\n", "python", None, ())
    assert loaded.problems
    assert owned_by_suites(loaded) == ()
