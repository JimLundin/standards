import base64
lazy from collections.abc import Mapping

from ordered.types import FrozenList, FrozenOrderedDict

PUSH_AS = "STANDARDS_PUSH_TOKEN"
SERVER = "https://github.com"
CACHE_IDS = ".actions_caches[].id"


def authorized(
    environment: Mapping[str, str], token: str
) -> FrozenOrderedDict[str, str]:
    count = int(environment.get("GIT_CONFIG_COUNT", "0"))
    server = environment.get("GITHUB_SERVER_URL", SERVER)
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    return FrozenOrderedDict({
        "GIT_CONFIG_COUNT": str(count + 1),
        f"GIT_CONFIG_KEY_{count}": f"http.{server}/.extraheader",
        f"GIT_CONFIG_VALUE_{count}": f"AUTHORIZATION: basic {basic}",
    })


def not_pushed(operation: str, diagnostic: str) -> str:
    return f"push-passes: {operation} failed: {diagnostic}\n"


def caches_of(repository: str, family: str, ref: str) -> str:
    return (
        f"repos/{repository}/actions/caches?key={family}&ref={ref}&per_page=100"
    )


def cache_of(repository: str, cache: str) -> str:
    return f"repos/{repository}/actions/caches/{cache}"


def cache_ids(listed: str) -> FrozenList[str]:
    return FrozenList(listed.split())


def gone(diagnostic: str) -> bool:
    return "(HTTP 404)" in diagnostic


def not_deleted(diagnostic: str) -> str:
    return f"stale-caches: gh api failed: {diagnostic.strip()}"


def deleted(count: int, family: str) -> str:
    return f"stale-caches: deleted {count} caches of {family}"
