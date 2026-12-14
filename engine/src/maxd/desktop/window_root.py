"""Which window a look's tree belongs to.

A look reads the focused window. When the app also shows dialog windows, the
tree gets a synthetic application root that lists the dialogs first and the
focused window last (:func:`maxd.desktop.windows.modal_first`). Code that asks
"is the same window still in front?" compares the focused window's key, never
that synthetic root's.
"""

from maxd.desktop.view import AxNode

#: The key of the root that holds dialog windows beside the focused one.
#: Walk keys start at 1, so it never names a real element.
APP_ROOT_KEY = 0


def focused_window_key(root: AxNode) -> int:
    """The key of the focused window in a look's tree rooted at ``root``."""
    if root.key == APP_ROOT_KEY and root.children:
        return root.children[-1].key
    return root.key
