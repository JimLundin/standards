from re import compile as regex
from typing import Final

from checks.base.catalog import RULE_FAMILY, Family, Rule, catalog
from checks.base.exceptions import FLAKY

from standards_rust.rules.rust_syntax import ASSERT_COMPARISON

API: Final = "api"
BOX: Final = "box"
UNUSED_PUBLIC: Final = "unused-public"

RUST_LINT: Final = regex(r"(?:clippy::)?[a-z_]+")
PUBLIC_ITEM: Final = regex(
    rf"{UNUSED_PUBLIC}:[A-Za-z0-9_]+(?:::[A-Za-z0-9_]+)?"
)

RUST_RULES: Final = catalog(
    "rust",
    entries=(
        Rule(
            kind=API,
            statement="A core library's public API takes and returns only data.",
        ),
        Rule(kind=FLAKY, statement="A test passes on its first run."),
        Rule(
            kind=BOX, statement="A core library holds no `Box`, `Rc` or `Arc`."
        ),
        Rule(
            kind=ASSERT_COMPARISON,
            statement="An inequality assertion is `assert_ne!`, which shows both values.",
        ),
        Family(
            kind=UNUSED_PUBLIC,
            statement=(
                "A library's public item is used outside its crate by code"
                " other than tests."
            ),
            pattern=PUBLIC_ITEM,
        ),
        Family(
            kind="attribute",
            statement="An `#[expect]` of a rustc or clippy lint carries an exception.",
            pattern=RUST_LINT,
        ),
        RULE_FAMILY,
    ),
)
