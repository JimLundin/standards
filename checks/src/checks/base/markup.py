from dataclasses import dataclass

lazy from ordered import FrozenList, FrozenOrderedDict


@dataclass(frozen=True, slots=True)
class XmlElement:
    tag: str
    attributes: FrozenOrderedDict[str, str]
    children: FrozenList[XmlElement]
