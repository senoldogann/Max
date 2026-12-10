"""A short, plain summary of a finished scheduled run."""

from maxd.store.conversation_text import short_line


def feed_summary(text: str) -> str:
    """Keep summary text to one line of at most 280 characters."""
    return short_line(text, 280)
