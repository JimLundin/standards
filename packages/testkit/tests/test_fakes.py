from pathlib import PurePath
from typing import Final

from checks.plan.selection import Selection
from librarian.core.holds import Aspect, CheckRun, Claimed, Read
from librarian.core.keys import CheckName, Scope
from librarian.core.selection import Exactly
from librarian.core.symbols import Function
from librarian.core.tree import File, RepoPath, Untracked, classify, parse_path
from std.collections import FrozenList, FrozenOrderedDict

from standards_testkit.contexts import logs_of
from standards_testkit.fakes import FakeKeys, chosen, edited, keys_of, path_of

WORK: Final = PurePath("/t/work")
FAKE: Final = FakeKeys.of(
    FrozenOrderedDict({
        "src/a.py": "def f():\n    return 1\n",
        "../outside.py": "x = 1\n",
    })
)


def test_a_missing_path_reads_as_the_working_folder() -> None:
    assert not path_of(None)
    assert path_of(WORK) == "/t/work"
    assert path_of("a.log") == "a.log"


def test_missing_notes_are_no_keys() -> None:
    assert keys_of(None) == ()
    assert keys_of(FrozenList(("k",))) == ("k",)


def test_a_run_without_a_selection_runs_every_check() -> None:
    assert chosen(None) == Selection()
    picked = Selection(mode="verify")
    assert chosen(picked) is picked


def test_only_edit_edits_its_arguments() -> None:
    assert edited(("edit", "a.py", "b.py")) == ("a.py", "b.py")
    assert edited(("pass", "a.py")) == ()


def test_logs_sit_beside_the_project_or_above_it_unless_given() -> None:
    assert logs_of(WORK, logs=None, beside=True) == PurePath("/t/logs")
    assert logs_of(WORK / "part", logs=None, beside=False) == PurePath(
        "/t/logs"
    )
    assert logs_of(WORK, logs=PurePath("/kept"), beside=True) == PurePath(
        "/kept"
    )


def file_at(text: str) -> File:
    path = parse_path(text)
    assert isinstance(path, RepoPath)
    return classify(path)


def test_fake_keys_track_only_the_valid_paths_they_are_given() -> None:
    tracked = file_at("src/a.py")

    assert FrozenList(map(str, FAKE.sources)) == ("src/a.py",)
    assert FAKE.tree.file(tracked.path) == tracked


def test_fake_keys_find_the_symbols_and_owner_of_a_tracked_file() -> None:
    tracked, untracked = file_at("src/a.py"), file_at("b.py")
    found = FAKE.symbols_in(tracked)
    assert isinstance(found, FrozenList)
    function = next(each for each in found if isinstance(each, Function))

    assert FAKE.owner(tracked, line=2) == function
    assert FAKE.symbols_in(untracked) == Untracked(path=untracked.path)
    assert FAKE.owner(untracked, line=1) == Untracked(path=untracked.path)


def test_fake_keys_key_a_run_by_its_reads() -> None:
    file = file_at("src/a.py")
    run = CheckRun(
        check=CheckName("python lint"),
        scope=Scope(path=file.path, part=None),
        pins=FrozenOrderedDict(),
    )
    body = Read(selection=Exactly(file=file), aspect=Aspect.BODY)

    assert FAKE.test_key(run, test=file) == FAKE.key(run, reads=(body,))
    assert FAKE.key(run, reads=(body,)) != FAKE.key(run, reads=())
    claimed = Claimed(run=run, reads=FrozenList((body,)))
    assert FAKE.keys((claimed,)) == FrozenOrderedDict({
        claimed: FAKE.key(run, reads=(body,))
    })
