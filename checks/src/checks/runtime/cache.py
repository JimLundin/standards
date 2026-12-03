import sys
from pathlib import Path

from checks.plan.tools import cache_parts
from checks.runtime.process import inherited


def cache_root() -> Path:
    home = str(Path.home())
    return Path(
        *cache_parts(inherited(), home, windows=sys.platform == "win32")
    )
