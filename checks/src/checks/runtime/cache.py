import sys
from pathlib import Path

from checks.runtime.process import inherited


def cache_root() -> Path:
    variables = inherited()
    if cache := variables.get("STANDARDS_CACHE"):
        return Path(cache)
    local = variables.get("LOCALAPPDATA")
    if local and sys.platform == "win32":
        return Path(local, "standards")
    home = variables.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(home, "standards")
