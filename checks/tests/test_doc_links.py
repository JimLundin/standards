lazy from collections.abc import Sequence

from ordered.types import FrozenOrderedDict

from checks.core.tools import request
from checks.core.tools import run as execute
from checks.core.values import Inputs
from tests.helpers import ran
lazy from checks.core.values import Outcome


def run(arguments: Sequence[str], given: Inputs) -> Outcome:
    return ran(request, execute, arguments, given)


INDEX = (
    "100644 a 0\tREADME.md\0"
    "100644 b 0\tdocs/guide.md\0"
    "100644 c 0\tdocs/image.png\0"
)
GUIDE = "# What's new?\n"


def test_missing_relative_file_and_heading_fail() -> None:
    command = ("doc-links", "index")
    inputs = Inputs(
        FrozenOrderedDict({
            "index": INDEX,
            "README.md": "[gone](docs/gone.md) [old](docs/guide.md#old)",
            "docs/guide.md": GUIDE,
        })
    )
    outcome = run(command, inputs)

    assert outcome.status == 1
    assert outcome.lines == (
        "README.md: docs/gone.md; fix: link to an existing project path",
        "README.md: docs/guide.md#old; fix: use an existing heading anchor",
        "Found 2 issues",
    )


def test_relative_files_directories_and_heading_anchors_resolve() -> None:
    command = ("doc-links", "index")
    inputs = Inputs(
        FrozenOrderedDict({
            "index": INDEX,
            "README.md": (
                "[guide](docs/guide.md#whats-new) [docs](docs/) "
                "![image](docs/image.png) [web](https://example.org/missing)"
            ),
            "docs/guide.md": (
                f"{GUIDE}[here](#whats-new) [readme](../README.md) "
                "[email](mailto:docs@example.org)"
            ),
        })
    )

    assert request(command, Inputs()).paths == ("index",)
    assert request(command, inputs).paths == (
        "index",
        "README.md",
        "docs/guide.md",
    )
    assert run(command, inputs).status == 0


def test_titles_encoded_paths_unicode_and_duplicate_headings_resolve() -> None:
    command = ("doc-links", "index")
    inputs = Inputs(
        FrozenOrderedDict({
            "index": INDEX + "100644 d 0\tdocs/other guide.md\0",
            "README.md": (
                '[duplicate](docs/other%20guide.md#caf%C3%A9-1 "Title")\n'
                "[image](docs/image.png#asset)\n"
                "`[literal](ignored.md)`\n"
                "\n```md\n[example](absent.md)\n```\n"
            ),
            "docs/other guide.md": "# Café\n\nCafé\n====\n",
        })
    )

    assert run(command, inputs).status == 0


def test_a_heading_inside_a_code_example_does_not_resolve() -> None:
    command = ("doc-links", "index")
    inputs = Inputs(
        FrozenOrderedDict({
            "index": INDEX,
            "README.md": "[guide](docs/guide.md#example)",
            "docs/guide.md": "```markdown\n# Example\n```\n",
        })
    )

    assert run(command, inputs).status == 1


def test_nested_projects_can_link_to_ancestors_without_checking_their_links() -> (
    None
):
    command = ("doc-links", "index", "docs/")
    inputs = Inputs(
        FrozenOrderedDict({
            "index": INDEX,
            "docs/guide.md": "[up](../README.md#here)",
            "README.md": "# Here\n\n[ignored](missing.md)",
        })
    )

    assert request(command, inputs).paths == (
        "index",
        "docs/guide.md",
        "README.md",
    )
    assert run(command, inputs).status == 0
