# Max architecture: engine and API: run artifacts

Part of [Max architecture: engine and API](../engine-api.md).

## Engine (maxd)

### Run artifacts (task 452)

The versioned device API serves a completed run file with
`GET /v1/runs/{run_id}/artifacts/{artifact_id}`. Local and paired devices use their usual bearer;
an artifact ID is not a bearer. Before using the route, a client must see `run_artifacts` in the `features` list in
`GET /v1/version`; an absent or false flag means this API-3 engine does not support it. Max records an opaque ID and file identity only after its browser
has fully saved a download. An internal publication entry point also accepts completed files made
by Max in the run's `outputs` folder; general file tools do not publish anything here. Old downloads
are not scanned or backfilled. A publication belongs to one run and its record is removed with that
run. The browser's local files keep their existing lifecycle. An app reply/chip is a later step.

Only the two fixed roots, `runs/<run_id>/downloads` and `runs/<run_id>/outputs` below Max's data
directory, can be opened. Every component is opened relative to held directory descriptors without
following symbolic links. Only the exact published, singly linked regular file is streamed from the
verified descriptor. The route has no directory listing, paths, or arbitrary local file reads.
It serves at most 200 MiB per artifact and four downloads at once; a stream stops if its device is
revoked. Responses are not cached, are sent as attachments with UTF-8 percent-encoded display names,
and do not permit MIME sniffing.
