import re

from checks.base.catalog import Family, Rule, catalog
from checks.base.exceptions import FLAKY, SHELL

API = "api"
BOX = "box"

RUST_LINT = re.compile(r"(?:clippy::)?[a-z_]+")

RUST_RULES = catalog(
    "rust",
    (
        Rule(API, "A core library's public API takes and returns only data."),
        Rule(
            SHELL, "Shell functions stay simple and a small share of the code."
        ),
        Rule(FLAKY, "A test passes on its first run."),
        Rule(BOX, "A core library holds no `Box`, `Rc` or `Arc`."),
        Family(
            "attribute",
            "An `#[expect]` of a rustc or clippy lint carries an exception.",
            RUST_LINT,
        ),
    ),
)
