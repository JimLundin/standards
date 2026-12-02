from ordered import FrozenList

from checks.plan.tools import Tool

SCC = Tool(
    "SCC",
    FrozenList(("scc", "--version")),
    "go install github.com/boyter/scc/v4@v{}",
    tier="release",
)
