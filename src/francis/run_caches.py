# Caches for one call of a hook, which assume the disk and the configuration do not
# change during it: each call runs the hook in a process of its own, and code that
# runs several hooks in one process, as the tests do, calls clear between them.
import functools
from collections.abc import Callable
from typing import Protocol, TypeVar, cast

_Function = TypeVar("_Function", bound=Callable[..., object])


class _Cached(Protocol):
    def cache_clear(self) -> None: ...


CACHED: list[_Cached] = []


def per_run(function: _Function) -> _Function:
    cached = functools.cache(function)
    CACHED.append(cached)
    return cast("_Function", cached)


def clear() -> None:
    for cached in CACHED:
        cached.cache_clear()
