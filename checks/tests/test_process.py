import sys
from typing import Final

from checks.runtime.process import pipe

PAYLOAD: Final = b"first\nsecond\n"
ECHOED: Final = 0
DIFFERENT: Final = 3
COMPARE: Final = (
    "import sys\n"
    f"raise SystemExit({ECHOED} if sys.stdin.buffer.read() == sys.argv[1].encode()"
    f" else {DIFFERENT})"
)


def test_pipe_feeds_the_payload_to_the_program_on_stdin() -> None:
    assert (
        pipe(PAYLOAD, sys.executable, "-c", COMPARE, PAYLOAD.decode()) == ECHOED
    )


def test_pipe_returns_a_failing_programs_status() -> None:
    assert pipe(PAYLOAD, sys.executable, "-c", COMPARE, "other") == DIFFERENT
