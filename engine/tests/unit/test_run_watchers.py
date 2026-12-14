"""The registry that decides whether an ended run needs a push."""

from maxd.run_watchers import RunWatchers


def test_an_unread_run_is_claimed_and_forgotten() -> None:
    watchers = RunWatchers()

    assert watchers.claim_unwatched("run-1") is True


def test_a_run_with_an_open_stream_is_not_claimed() -> None:
    watchers = RunWatchers()

    with watchers.watching("run-1"):
        assert watchers.claim_unwatched("run-1") is False


def test_two_readers_keep_the_run_watched_until_the_last_leaves() -> None:
    watchers = RunWatchers()

    with watchers.watching("run-1"):
        with watchers.watching("run-1"):
            assert watchers.claim_unwatched("run-1") is False
        assert watchers.claim_unwatched("run-1") is False
    assert watchers.claim_unwatched("run-1") is True


def test_a_reader_that_took_the_run_end_blocks_the_claim_once() -> None:
    watchers = RunWatchers()
    watchers.delivered("run-1")

    # The stream closed after its terminal event, so the reply is on screen.
    assert watchers.claim_unwatched("run-1") is False
    # The claim forgets it: at most one push is ever decided per run.
    assert watchers.claim_unwatched("run-1") is True


def test_the_stream_leaving_after_another_run_ends_changes_nothing() -> None:
    watchers = RunWatchers()

    with watchers.watching("run-1"):
        pass

    assert watchers.claim_unwatched("run-2") is True
