"""What the page or app around a target says about committing there.

Hosts are matched by domain suffix on label boundaries, so
"messenger.com" covers www.messenger.com but not evilmessenger.com.
"""

from urllib.parse import urlparse

from maxd.agent.gate import vocabulary as v
from maxd.agent.gate.text import fold
from maxd.net.addresses import browser_host


def _host(url: str) -> str:
    try:
        return browser_host(urlparse(url).hostname or "")
    except (UnicodeError, ValueError):
        return ""


def _on_domain(host: str, domain: str) -> bool:
    return host == domain or host.endswith(f".{domain}")


def _in_section(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(f"{prefix}/")


def _path_segments(url: str) -> frozenset[str]:
    return frozenset(
        fold(segment).replace(" ", "-") for segment in urlparse(url).path.split("/") if segment
    )


def is_checkout_url(url: str) -> bool:
    if _host(url).split(".")[0] in v.CHECKOUT_HOST_LABELS:
        return True
    return bool(_path_segments(url) & v.CHECKOUT_PATH_SEGMENTS)


def is_cart_url(url: str) -> bool:
    return bool(_path_segments(url) & v.CART_PATH_SEGMENTS)


def is_subscription_url(url: str) -> bool:
    return bool(set(fold(urlparse(url).path).split()) & v.SUBSCRIPTION_PATH_TOKENS)


def is_message_page(url: str) -> bool:
    """Whether Return in a compose box on this page sends a message."""
    host = _host(url)
    if any(_on_domain(host, domain) for domain in v.MESSAGE_DOMAINS):
        return True
    path = urlparse(url).path.casefold()
    return any(
        _on_domain(host, domain) and _in_section(path, prefix)
        for domain, prefix in v.MESSAGE_SECTIONS
    )


def is_run_chord(key: str) -> bool:
    """Cmd+R, which runs the open script or shortcut."""
    tokens = fold(key).split()
    return len(tokens) > 1 and tokens[-1] == "r" and bool(set(tokens[:-1]) & v.RUN_KEY_MODIFIERS)
