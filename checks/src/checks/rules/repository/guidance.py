from typing import Final

from std.collections import FrozenOrderedDict

lazy from checks.base.exceptions import RuleId
lazy from checks.base.guidance import Guided

GUIDED: Final[FrozenOrderedDict[RuleId, Guided]] = FrozenOrderedDict()
