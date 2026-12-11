from collections.abc import Container
from pathlib import Path

class Item:
    name: str
    confidence: int
    message: str
    filename: Path
    first_lineno: int

class Vulture:
    exit_code: int
    defined_imports: list[Item]
    used_names: Container[str]
    def scan(self, code: str, filename: Path) -> None: ...
    def get_unused_code(self) -> list[Item]: ...
