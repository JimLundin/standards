import sys
from typing import Final

import pytest

from checks.runtime.process import TimedOutError, pipe, run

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


HANG: Final = "import time; time.sleep(30)"
PRINT: Final = "print('done')"


def test_run_raises_timed_out_naming_the_command_past_its_timeout() -> None:
    with pytest.raises(TimedOutError, match=r"timed out after 0\.2s") as raised:
        _ = run(sys.executable, "-c", HANG, timeout=0.2)
    assert raised.value.command == sys.executable


def test_run_within_its_timeout_returns_the_untimed_result() -> None:
    timed = run(sys.executable, "-c", PRINT, timeout=30)
    untimed = run(sys.executable, "-c", PRINT)
    assert timed.returncode == untimed.returncode
    assert timed.stdout == untimed.stdout
