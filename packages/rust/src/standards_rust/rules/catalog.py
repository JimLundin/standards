import re
from typing import Final

from checks.base.catalog import RULE_FAMILY, Family, Rule, catalog
from checks.base.exceptions import FLAKY, SHELL

from standards_rust.rules.rust_syntax import ASSERT_COMPARISON

API: Final = "api"
BOX: Final = "box"
UNUSED_PUBLIC: Final = "unused-public"

RUST_LINT: Final = re.compile(r"(?:clippy::)?[a-z_]+")
PUBLIC_ITEM: Final = re.compile(
    rf"{UNUSED_PUBLIC}:[A-Za-z0-9_]+(?:::[A-Za-z0-9_]+)?"
)

RUST_RULES: Final = catalog(
    "rust",
    (
        Rule(API, "A core library's public API takes and returns only data."),
        Rule(
            SHELL, "Shell functions stay simple and a small share of the code."
        ),
        Rule(FLAKY, "A test passes on its first run."),
        Rule(BOX, "A core library holds no `Box`, `Rc` or `Arc`."),
        Rule(
            ASSERT_COMPARISON,
            "An inequality assertion is `assert_ne!`, which shows both values.",
        ),
        Family(
            UNUSED_PUBLIC,
            (
                "A library's public item is used outside its crate by code"
                " other than tests."
            ),
            PUBLIC_ITEM,
        ),
        Family(
            "attribute",
            "An `#[expect]` of a rustc or clippy lint carries an exception.",
            RUST_LINT,
        ),
        RULE_FAMILY,
    ),
)
