"""The limits of composer attachments (docs/composer-attachments.md, "Limits")."""

#: Attachments one message may carry.
MAX_PER_MESSAGE = 5

#: An image's longest edge after the client's conversion.
MAX_IMAGE_EDGE = 2048

#: An image's size after the client's conversion, and after the engine's strip.
MAX_IMAGE_BYTES = 5 * 1024 * 1024

#: A PDF's size and its page count.
MAX_PDF_BYTES = 20 * 1024 * 1024
MAX_PDF_PAGES = 100

#: A text file's size.
MAX_TEXT_BYTES = 5 * 1024 * 1024

#: The most bytes one upload may stream in, whatever its kind turns out to be.
MAX_UPLOAD_BYTES = MAX_PDF_BYTES

#: The stored bytes of every file one message carries, together. A run sends
#: only its own message's files, so this also bounds what one run sends.
MAX_MESSAGE_BYTES = 20 * 1024 * 1024

#: The PDF pages one message carries, together: the provider reads at most
#: this many in one request, so two files that each pass alone can fail together.
MAX_MESSAGE_PDF_PAGES = MAX_PDF_PAGES

#: The stored attachments one data dir keeps; over it an upload answers 507.
MAX_STORED_BYTES = 2 * 1024 * 1024 * 1024

#: New uploads one device may make per hour; over it an upload answers 429.
MAX_UPLOADS_PER_HOUR = 60

#: An upload no message claims is swept after this many seconds.
UNCLAIMED_MAX_AGE_SECONDS = 24 * 60 * 60

#: How often the sweep runs while maxd is up.
SWEEP_INTERVAL_SECONDS = 60 * 60

#: A name's length, in characters, after sanitising.
MAX_NAME_CHARS = 120
