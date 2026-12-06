from ordered.types import FrozenList, FrozenOrderedDict


def words(text: str) -> FrozenList[str]:
    return FrozenList(word.lower() for word in text.split())


def counts(text: str) -> FrozenOrderedDict[str, int]:
    found = words(text)
    return FrozenOrderedDict(
        (word, found.count(word)) for word in dict.fromkeys(found)
    )


def report(text: str) -> str:
    return "".join(f"{word} {count}\n" for word, count in counts(text).items())
