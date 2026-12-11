"""Pure handling of display names and forwarded rate-limit identities."""

from ipaddress import ip_address
from unicodedata import category, normalize


def clean_display(value: str) -> str:
    allowed = (char for char in value if category(char) not in {"Cc", "Cf", "Cs", "Zl", "Zp"})
    return normalize("NFC", "".join(allowed)).strip()


def device_name(value: str) -> str:
    name = clean_display(value)
    if not 1 <= len(name) <= 64:
        raise ValueError("Device name must be 1 to 64 characters.")
    return name


def renamed_device_name(value: str) -> str:
    """An owner-chosen device name: trimmed, 1 to 60 characters."""
    name = clean_display(value)
    if not 1 <= len(name) <= 60:
        raise ValueError("Device name must be 1 to 60 characters.")
    return name


def caller_identity(
    tailnet: bool, peer: str, login_header: str, forwarded: str
) -> tuple[str, str | None]:
    """Proxy headers inform limits/display only, never permissions."""
    if not tailnet:
        return f"peer:{peer}", None
    login = clean_display(login_header)[:254]
    if login:
        return f"login:{login.casefold()}", login
    try:
        # The proxy appends its observed client at the right edge.
        forwarded_peer = ip_address(forwarded.rsplit(",", 1)[-1].strip())
    except ValueError:
        return f"peer:{peer}", None
    return f"forwarded:{forwarded_peer}", None
