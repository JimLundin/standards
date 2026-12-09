from collections import Counter
from typing import Final, Literal, final
lazy from collections.abc import Sequence

from standards_runtime.collections import FrozenOrderedDict
from standards_runtime.records import record

MUTATION_SCORE: Final = 80

type Fate = Literal["killed", "survived", "uncovered"]


@final
@record
class Tally:
    killed: int = 0
    survived: int = 0
    uncovered: int = 0

    def counted(self) -> int:
        return self.killed + self.survived + self.uncovered

    def passes(self) -> bool:
        return self.killed * 100 >= MUTATION_SCORE * self.counted()

    def text(self) -> str:
        counted = self.counted()
        score = self.killed * 100 // counted if counted else 100
        judged = "passes" if self.passes() else f"is below {MUTATION_SCORE}%"
        return (
            f"kill score {score}% ({self.killed} of {counted} counted"
            f" mutants killed) {judged}"
        )


def tallied(fates: Sequence[Fate]) -> Tally:
    counts = FrozenOrderedDict(Counter(fates))
    return Tally(
        killed=counts.get("killed", 0),
        survived=counts.get("survived", 0),
        uncovered=counts.get("uncovered", 0),
    )
