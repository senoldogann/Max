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
