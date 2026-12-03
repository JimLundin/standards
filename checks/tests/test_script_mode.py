import hashlib

import pytest

from checks.rules.repository.script_mode import mode_version


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize(
    ("exceptions", "named"), [("abc123", "abc123"), (None, "missing")]
)
def test_a_mode_version_digests_the_index_and_worktree_and_names_exceptions(
    exceptions: str | None, named: str
) -> None:
    found = mode_version(b"index", b"worktree", exceptions)
    assert found == f"{digest(b'index')}:{digest(b'worktree')}:{named}"
