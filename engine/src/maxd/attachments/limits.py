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

#: A video's size (task 574). No duration limit: the bytes are the bound,
#: and no provider receives them, so nothing downstream needs a smaller one.
MAX_VIDEO_BYTES = 200 * 1024 * 1024

#: An image's size as uploaded, before the engine strips its metadata. The
#: stored image is bounded by MAX_IMAGE_BYTES; this keeps the raw body a
#: client may stream for one photo at the cap every upload had before video
#: raised it, so a photo cannot smuggle a video-sized body past the strip.
MAX_IMAGE_UPLOAD_BYTES = MAX_PDF_BYTES

#: The most bytes one upload may stream in, whatever its kind turns out to
#: be: a video's limit, the largest any kind allows. Each other kind's own
#: limit is then enforced on the validated bytes (attachments.prepare).
MAX_UPLOAD_BYTES = MAX_VIDEO_BYTES

#: The stored bytes of the non-video files one message carries, together. A
#: run sends only its own message's files, so this also bounds what one run
#: sends a provider; a video never reaches a provider and is totalled apart.
MAX_MESSAGE_BYTES = 20 * 1024 * 1024

#: The stored bytes of the videos one message carries, together: one video
#: at its own limit, or smaller ones summing to it. Without its own total,
#: five videos could claim a gigabyte for one message.
MAX_MESSAGE_VIDEO_BYTES = MAX_VIDEO_BYTES

#: The PDF pages one message carries, together: the provider reads at most
#: this many in one request, so two files that each pass alone can fail together.
MAX_MESSAGE_PDF_PAGES = MAX_PDF_PAGES

#: The stored attachments one data dir keeps; over it an upload answers 507.
MAX_STORED_BYTES = 2 * 1024 * 1024 * 1024

#: New uploads one device may make per hour; over it an upload answers 429.
MAX_UPLOADS_PER_HOUR = 60

#: Uploads one device may have in flight at once; over it an upload
#: answers 429 (task 646). The apps upload one file at a time, so two
#: leaves room for a retry overlapping the attempt it replaces, and
#: bounds one device's staged bytes at two uploads' worth however
#: many it starts in parallel.
MAX_CONCURRENT_UPLOADS_PER_DEVICE = 2

#: An upload no message claims is swept after this many seconds.
UNCLAIMED_MAX_AGE_SECONDS = 24 * 60 * 60

#: How often the sweep runs while maxd is up.
SWEEP_INTERVAL_SECONDS = 60 * 60

#: A name's length, in characters, after sanitising.
MAX_NAME_CHARS = 120
