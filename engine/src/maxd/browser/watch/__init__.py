"""What a tab's page wrote to the console and asked its servers for.

``TabWatch`` keeps both per run; the modules under it are pure readers, so
each can be tested without Chromium. Ported from Dot's ``console.py``,
``network.py`` and ``extract.py`` at commit ``c72dfdb3e``.
"""

from maxd.browser.watch.tabs import TabWatch

__all__ = ["TabWatch"]
