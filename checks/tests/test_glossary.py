from ordered import FrozenOrderedDict

from checks.core.tools import request, run
from checks.core.values import Inputs

GLOSSARY = (
    "# Terms\n\n"
    "## Core\n\n"
    "The part that makes decisions.\n"
    "_Avoid_: factory, decision maker\n\n"
    "**Shell**:\n"
    "The part that applies decisions.\n"
    "_Avoid_: adapter, which names an unrelated concept\n\n"
    "**Factory reset**:\n"
    "Restores the defaults.\n"
)
INDEX = (
    "100644 a 0\tGLOSSARY.md\0"
    "100644 b 0\tdocs/guide.md\0"
    "100644 c 0\tdocs/figure.svg\0"
    "100644 d 0\tother.md\0"
)
COMMAND = ("glossary", "index", "docs/")


def inputs(markdown: str = "", svg: str = "") -> Inputs:
    return Inputs(
        FrozenOrderedDict({
            "index": INDEX,
            "GLOSSARY.md": GLOSSARY,
            "docs/guide.md": markdown,
            "docs/figure.svg": svg,
            "other.md": "The factory.",
        })
    )


def test_project_glossary_and_scoped_docs_are_inputs() -> None:
    assert request(COMMAND, Inputs()).paths == ("index",)
    assert request(COMMAND, inputs()).paths == (
        "index",
        "GLOSSARY.md",
        "docs/guide.md",
        "docs/figure.svg",
    )


def test_visible_markdown_reports_file_line_and_preferred_term() -> None:
    markdown = (
        "# The FACTORY\n\n"
        "The docs call it a\n"
        "[decision **maker**](factory.md).\n\n"
        "An **adapter** runs it.\n"
    )
    outcome = run(COMMAND, inputs(markdown))
    assert outcome.status == 1
    assert outcome.lines == (
        'guide.md:1: "FACTORY"; fix: use "Core"',
        'guide.md:4: "decision maker"; fix: use "Core"',
        'guide.md:6: "adapter"; fix: use "Shell"',
        "Found 3 issues",
    )


def test_corrected_docs_and_glossary_declarations_pass() -> None:
    markdown = (
        "# The core\n\n"
        "The core is neither a factoryship nor factories.\n"
        "Use a factory reset, which names an unrelated concept.\n"
        "[The code](factory.md) uses `factory`.\n\n"
        "```md\n"
        "# Factory\n"
        "```\n"
    )
    assert run(("glossary", "index"), inputs(markdown)).lines == (
        'other.md:1: "factory"; fix: use "Core"',
        "Found 1 issues",
    )
    assert run(COMMAND, inputs(markdown)).status == 0


def test_svg_labels_are_checked_and_attributes_and_comments_are_skipped() -> (
    None
):
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" id="factory">\n'
        "  <!-- factory -->\n"
        "  <text>\n"
        "    An &#97;dapter\n"
        "    <tspan>uses the FACTORY.</tspan>\n"
        "  </text>\n"
        "</svg>\n"
    )
    assert run(COMMAND, inputs(svg=svg)).lines == (
        'figure.svg:4: "adapter"; fix: use "Shell"',
        'figure.svg:5: "FACTORY"; fix: use "Core"',
        "Found 2 issues",
    )


def test_locations_follow_multiline_code_and_punctuation() -> None:
    assert run(COMMAND, inputs("Use `one\ntwo` and the factory.\n")).lines == (
        'guide.md:2: "factory"; fix: use "Core"',
        "Found 1 issues",
    )


def test_svg_locations_follow_multiline_tags() -> None:
    assert run(
        COMMAND,
        inputs(
            svg='<svg><text>Use the <tspan\n x="1">factory</tspan>.</text></svg>'
        ),
    ).lines == ('figure.svg:2: "factory"; fix: use "Core"', "Found 1 issues")
