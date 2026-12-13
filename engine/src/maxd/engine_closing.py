"""The error every run entry point raises once engine shutdown has begun."""


class EngineClosing(Exception):
    """No new run is started during shutdown; the caller treats it as not started."""
