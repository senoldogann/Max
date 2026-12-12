"""What may name an app for the ``open`` step (task 323): a bundle ID or a name.

Never a document, folder, URL or option: ``open -a Mail file.eml`` would be a
path to sending. Kept apart from ``maxd.desktop.apps`` so step validation
needs no driver code.
"""

import re

_BUNDLE_SHAPE = re.compile(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+\Z")
NOT_AN_APP = "Open an app by its bundle ID or name, never a file, folder or link."


def is_bundle_id(app: str) -> bool:
    return _BUNDLE_SHAPE.match(app) is not None


def is_app_identifier(app: str) -> bool:
    """Whether ``app`` names an app, and could not be a path, link or option."""
    if not app or app != app.strip() or app[0] in "-.~":
        return False
    if any(c in "/:\\" or ord(c) < 32 or ord(c) == 127 for c in app):
        return False
    return not app.casefold().endswith(".app")
