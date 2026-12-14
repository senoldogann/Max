# Accepted breaking API changes

`engine/openapi.json` is the accepted API contract. Additions are free.
A breaking removal (a path, operation, schema, field or enum value that
the previous committed schema had and the new one does not) passes the
tests only when it is listed here with a reason, one per line:

    - removed path /v1/example — replaced by /v1/example-v2 in task 000

Regenerating `openapi.json` alone does not accept a removal. Entries stay
as the record of what was accepted and why.

## Accepted

None yet.

## The stable-tag gate (task 365)

This file accepts removals against the previous committed schema only.
It cannot accept anything against the baseline (the build installed on
the owner's devices, named by the newest `stable-*` tag, read from
that tag's own `engine/openapi.json`, and from its
`engine/live-schema.json` for the live socket's messages once a tag
carries that file): breaking differences there need
the API version bumped past the baseline's, and an unclassified
difference fails until the classifier learns it, with a rule and a
test. Only tagged builds are a supported pair. What the gate cannot
see is listed in the docstring of `tests/support/api_compat.py`.
