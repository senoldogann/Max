"""Ending a run in a test database the way production ends it."""

from maxd.providers.base import Done, Error
from maxd.store import RunStore


def finish_run(store: RunStore, run_id: str, event: Done | Error) -> None:
    """End an in-flight run with its terminal event.

    Production has no writer that sets a terminal status on its own: a run
    ends through the guarded update and the event in one transaction. A test
    that needs a finished run passes the event that ends it.
    """
    run = store.get_run(run_id)
    assert run is not None, run_id
    assert store.finish_existing_run(run, event, "")
