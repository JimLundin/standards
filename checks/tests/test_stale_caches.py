import sys
lazy from pathlib import Path

import pytest

from checks.cli import commanded_by

GH = f"""\
#!{sys.executable}
import os
import sys

with open(os.environ["CALLS"], "a", encoding="utf-8") as calls:
    calls.write(" ".join(sys.argv[1:]) + "\\n")
deleting = "DELETE" in sys.argv
if deleting and sys.argv[-1].endswith("/" + os.environ.get("GONE", "")):
    print("gh: Not Found (HTTP 404)", file=sys.stderr)
    sys.exit(1)
if os.environ.get("FAILING") == ("delete" if deleting else "list"):
    print("gh: HTTP 403", file=sys.stderr)
    sys.exit(1)
if not deleting:
    print(os.environ["LISTED"], end="")
"""
LISTING = (
    "api --paginate --jq .actions_caches[].id"
    " repos/o/r/actions/caches?key=p-Linux-1-&ref=refs/heads/main&per_page=100"
)


@pytest.fixture
def calls(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    stub = tmp_path / "bin/gh"
    stub.parent.mkdir()
    _ = stub.write_text(GH, encoding="utf-8")
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", str(stub.parent))
    monkeypatch.setenv("CALLS", str(tmp_path / "calls"))
    monkeypatch.setenv("LISTED", "7\n9\n")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("GITHUB_REF", "refs/heads/main")
    return tmp_path / "calls"


def test_the_caches_of_the_family_on_the_ref_are_deleted(
    calls: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert commanded_by(("stale-caches", "p-Linux-1-")) == 0
    assert calls.read_text(encoding="utf-8").splitlines() == [
        LISTING,
        "api -X DELETE repos/o/r/actions/caches/7",
        "api -X DELETE repos/o/r/actions/caches/9",
    ]
    assert capsys.readouterr().out == (
        "stale-caches: deleted 2 caches of p-Linux-1-\n"
    )


def test_no_cache_is_nothing_to_delete(
    calls: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("LISTED", "")
    assert commanded_by(("stale-caches", "p-Linux-1-")) == 0
    assert calls.read_text(encoding="utf-8").splitlines() == [LISTING]
    assert capsys.readouterr().out == (
        "stale-caches: deleted 0 caches of p-Linux-1-\n"
    )


def test_a_cache_already_gone_counts_as_deleted(
    calls: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("GONE", "7")
    assert commanded_by(("stale-caches", "p-Linux-1-")) == 0
    assert len(calls.read_text(encoding="utf-8").splitlines()) == 3
    assert capsys.readouterr().out == (
        "stale-caches: deleted 2 caches of p-Linux-1-\n"
    )


@pytest.mark.parametrize(("failing", "made"), [("list", 1), ("delete", 2)])
def test_a_failed_request_stops_the_deletion(
    calls: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    failing: str,
    made: int,
) -> None:
    monkeypatch.setenv("FAILING", failing)
    assert commanded_by(("stale-caches", "p-Linux-1-")) == 1
    assert len(calls.read_text(encoding="utf-8").splitlines()) == made
    told = capsys.readouterr()
    assert not told.out
    assert told.err == "stale-caches: gh api failed: gh: HTTP 403\n"


def test_a_missing_gh_stops_the_deletion(
    calls: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (calls.parent / "bin/gh").unlink()
    assert commanded_by(("stale-caches", "p-Linux-1-")) == 1
    assert capsys.readouterr().err.startswith("stale-caches: gh api failed: ")
