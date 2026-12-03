from dataclasses import dataclass

lazy from ordered.types import FrozenList, FrozenOrderedDict


@dataclass(frozen=True, slots=True)
class XmlElement:
    tag: str
    attributes: FrozenOrderedDict[str, str]
    children: FrozenList[XmlElement]
