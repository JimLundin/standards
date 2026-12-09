import pytest
from standards_runtime.collections import FrozenOrderedDict

from standards_testkit.recorded import (
    Output,
    Recording,
    encoded,
    named,
    recording_of,
    untouched,
)


def test_a_recording_is_encoded_as_sorted_indented_json() -> None:
    recording = Recording(
        tools=FrozenOrderedDict({"RUFF": "2", "OXLINT": "1"}),
        outputs=FrozenOrderedDict({"ruff.json": Output(status=1, text="{}")}),
    )

    assert encoded(recording) == (
        "{\n"
        '  "outputs": {\n'
        '    "ruff.json": {\n'
        '      "status": 1,\n'
        '      "text": "{}"\n'
        "    }\n"
        "  },\n"
        '  "tools": {\n'
        '    "OXLINT": "1",\n'
        '    "RUFF": "2"\n'
        "  }\n"
        "}\n"
    )


def test_a_word_is_named_by_the_file_after_its_option() -> None:
    assert named(("--out=report.json", "/l/knip.json", 3)) == (
        "report.json",
        "knip.json",
    )


def test_a_recording_pins_only_logged_outputs_and_defaults_the_rest() -> None:
    recording = recording_of(
        FrozenOrderedDict({"ruff.json": "a", "extra.log": "b"}),
        statuses=FrozenOrderedDict({"ruff.json": 1}),
        outputs=FrozenOrderedDict({
            "ruff.json": ("RUFF", "TY"),
            "absent.json": ("OXLINT",),
        }),
        versions=FrozenOrderedDict({"RUFF": "0.9"}),
    )

    assert recording == Recording(
        tools=FrozenOrderedDict({"RUFF": "0.9", "TY": ""}),
        outputs=FrozenOrderedDict({
            "ruff.json": Output(status=1, text="a"),
            "extra.log": Output(status=0, text="b"),
        }),
    )


def test_changed_files_are_listed_in_the_failure() -> None:
    untouched(())

    with pytest.raises(
        RuntimeError, match=r"^the gate changed the files a, b$"
    ):
        untouched(("a", "b"))
