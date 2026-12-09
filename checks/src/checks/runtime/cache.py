import sys
from pathlib import Path
lazy from collections.abc import Mapping

from checks.plan.tools import cache_parts


def cache_root(environment: Mapping[str, str]) -> Path:
    home = environment.get("HOME") or str(Path.home())
    return Path(
        *cache_parts(environment, home, windows=sys.platform == "win32")
    )
