"""Composer attachments: stored files, their limits and their model input.

The contract is ``docs/composer-attachments.md``. This package holds the
pure pieces (type sniffing, names, limits, the per-message totals,
provider support); the store and the API adapters live in ``maxd.store.attachments``
and ``maxd.api.attachments``.
"""

from maxd.attachments.records import (
    AttachmentKind,
    AttachmentRecord,
    PromptAttachment,
)

__all__ = ["AttachmentKind", "AttachmentRecord", "PromptAttachment"]
