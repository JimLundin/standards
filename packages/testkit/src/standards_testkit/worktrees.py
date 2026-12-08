lazy from collections.abc import Mapping
lazy from pathlib import Path

import pygit2
lazy import pytest


def write(folder: Path, files: Mapping[str, str]) -> None:
    for path, text in files.items():
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        _ = (folder / path).write_text(text, encoding="utf-8", newline="\n")


def tracked(root: Path) -> None:
    index = pygit2.Repository(str(root)).index
    index.add_all()
    index.write()


def repository(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    write(tmp_path, {"gitconfig": ""})
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.delenv("GIT_CONFIG_COUNT", raising=False)
    (tmp_path / "logs").mkdir()
    _ = pygit2.init_repository(str(tmp_path / "work"))
    return tmp_path / "work"


def held(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.is_file() else ""
