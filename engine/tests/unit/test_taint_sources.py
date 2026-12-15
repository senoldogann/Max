from maxd.agent.taint_sources import taints_conversation


def test_desktop_act_taints_like_desktop_look() -> None:
    """Task 628 phase 1 review: desktop_act's result ends with the same fenced
    look at the app as desktop_look, and the prompt now acts on it without another
    look, so an app opened with desktop_act must mark the conversation too."""
    assert taints_conversation("desktop_look")
    assert taints_conversation("desktop_act")


def test_flight_search_taints_the_conversation() -> None:
    """Found in review-563 (task 616): the daemon builds flight_search with the
    no-op untrusted hook, like web_search, so this set alone marks a conversation
    that read Kiwi.com's quotes; taking the tool out of it failed no test."""
    assert taints_conversation("flight_search")
