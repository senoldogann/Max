"""The errors every run entry point raises once shutdown or an erase has begun."""


class EngineClosing(Exception):
    """No new run is started during shutdown; the caller treats it as not started."""


class EngineErasing(EngineClosing):
    """No new run is started while the owner's erase runs (recheck-386-r2, fix 1).

    A subclass, so every caller that treats a closing launcher as "not
    started" does the same here; the routes answer it with its own code.
    """
