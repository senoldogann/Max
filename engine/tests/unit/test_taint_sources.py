from maxd.agent.taint_sources import taints_conversation


def test_desktop_act_taints_like_desktop_look() -> None:
    """Task 628 phase 1 review: desktop_act's result ends with the same fenced
    look at the app as desktop_look, and the prompt now acts on it without another
    look, so an app opened with desktop_act must mark the conversation too."""
    assert taints_conversation("desktop_look")
    assert taints_conversation("desktop_act")
