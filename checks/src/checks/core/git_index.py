from dataclasses import dataclass

from ordered.types import FrozenList


@dataclass(frozen=True, slots=True)
class File:
    path: str
    blob: str

    @property
    def mode(self) -> str:
        mode, _, _ = self.blob.partition(" ")
        return mode


def parse_record(record: str) -> File:
    stat, _, path = record.partition("\t")
    if not path:
        message = "Git index record has no path"
        raise ValueError(message)
    mode, blob, _ = stat.split()
    return File(path, f"{mode} {blob}")


def listing(text: str) -> FrozenList[File]:
    return FrozenList(
        parse_record(record) for record in text.split("\0") if record
    )
