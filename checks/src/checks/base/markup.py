from typing import final

from standards_runtime.records import record
lazy from standards_runtime.collections import FrozenList, FrozenOrderedDict


@final
@record
class XmlElement:
    tag: str
    attributes: FrozenOrderedDict[str, str]
    children: FrozenList[XmlElement]

    def attribute(self, name: str) -> str:
        return self.attributes.get(name, "")
