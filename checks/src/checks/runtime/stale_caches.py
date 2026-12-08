from ordered.types import FrozenList

from checks.base.values import Outcome
from checks.rules.repository.actions import (
    CACHE_IDS,
    cache_ids,
    cache_of,
    caches_of,
    deleted,
    gone,
    not_deleted,
)
from checks.runtime.process import run


class ApiError(Exception):
    diagnostic: str

    def __init__(self, diagnostic: str) -> None:
        super().__init__(diagnostic)
        self.diagnostic = diagnostic


def api(*arguments: str) -> str:
    try:
        done = run("gh", "api", *arguments)
    except OSError as error:
        raise ApiError(str(error)) from error
    if done.returncode:
        raise ApiError(done.stderr)
    return done.stdout


def delete_cache(cache: str) -> None:
    try:
        _ = api("-X", "DELETE", cache)
    except ApiError as stop:
        if not gone(stop.diagnostic):
            raise


def delete_stale(repository: str, family: str, ref: str) -> Outcome:
    listing = ("--paginate", "--jq", CACHE_IDS)
    try:
        found = cache_ids(api(*listing, caches_of(repository, family, ref)))
        for cache in found:
            delete_cache(cache_of(repository, cache))
    except ApiError as stop:
        return Outcome(FrozenList((not_deleted(stop.diagnostic),)), 1)
    return Outcome(FrozenList((deleted(len(found), family),)))
