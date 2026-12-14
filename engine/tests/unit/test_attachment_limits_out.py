"""Unit test: the attachment limits the version answer publishes (task 248, step 1).

The apps decode these names; renaming or dropping one is a contract change,
so the shape is pinned here and the values against the constants in
tests/integration/test_attachments_api.py.
"""

from maxd.api.message_attachments import attachment_limits
from maxd.api.responses import AttachmentLimitsOut


def test_the_published_limits_have_a_fixed_shape() -> None:
    assert set(AttachmentLimitsOut.model_fields) == {
        "max_per_message",
        "max_message_bytes",
        "max_message_pdf_pages",
        "max_upload_bytes",
        "image_max_edge_px",
        "image_max_bytes",
        "image_media_types",
        "pdf_max_bytes",
        "pdf_max_pages",
        "text_max_bytes",
        "text_suffixes",
    }


def test_the_published_limits_hold_together() -> None:
    limits = attachment_limits()
    assert limits.max_message_bytes >= limits.max_upload_bytes >= limits.pdf_max_bytes
    assert limits.image_max_bytes <= limits.max_upload_bytes
    assert limits.text_max_bytes <= limits.max_upload_bytes
    assert all(suffix.startswith(".") for suffix in limits.text_suffixes)
