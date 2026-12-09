from hashlib import sha256
lazy from collections.abc import Sequence

from standards_runtime.collections import FrozenList


def inside(folder: str, *, directory: str, root: str) -> bool:
    return bool(folder) and directory == f"{root}/{folder}"


def listing_key(listing: Sequence[bytes | None]) -> str | None:
    found = FrozenList(line for line in listing if line is not None)
    if not listing or len(found) != len(listing):
        return None
    return sha256(b"".join(found)).hexdigest()
