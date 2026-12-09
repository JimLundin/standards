from dataclasses import dataclass
from typing import final

lazy from standards_runtime.ordered import FrozenList, FrozenOrderedDict


@final
@dataclass(frozen=True, slots=True)
class XmlElement:
    tag: str
    attributes: FrozenOrderedDict[str, str]
    children: FrozenList[XmlElement]

    def attribute(self, name: str) -> str:
        return self.attributes.get(name, "")
