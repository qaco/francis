# The caches of francis, which hold for one run of a hook.
import importlib
import pkgutil

import francis
from francis import run_caches


def test_every_cache_is_cleared_between_runs() -> None:
    for module_info in pkgutil.walk_packages(francis.__path__, "francis."):
        module = importlib.import_module(module_info.name)
        for name, value in vars(module).items():
            if not isinstance(value, type) and callable(
                getattr(value, "cache_clear", None)
            ):
                assert value in run_caches.CACHED, f"{module.__name__}.{name}"
