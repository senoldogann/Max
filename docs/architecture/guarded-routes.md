# Guarded routes

How a new route merges at the same API version, and what the contract gate still cannot see (task 526).

## Why

The API version stays at 3 (decision 2491). The contract gate (`engine/tests/support/api_compat*.py`,
`engine/tests/integration/test_api_compat_gate.py`) compares HEAD's `engine/openapi.json` with the newest
`stable-*` tag's copy for both pairs. For the new app with the old engine, an added route is breaking unless
the new app reaches it only when the old engine would have told it not to. The gate cannot read the app's
code, so the app declares each such guard in a list and proves it in a MaxKit test.

## The rule

`apps/MaxKit/Sources/MaxKit/Resources/guarded-routes.json` is a JSON array of
`{"route": "METHOD /path", "capability": "name"}`, with the path template exactly as in `openapi.json`. The
gate reads it from HEAD, because the new app is the side that calls the route. For a route HEAD serves and
the baseline does not (`support.api_compat_guarded.route_added`):

- old app, new engine: always compatible, because the old app does not know the route;
- new app, old engine: compatible only when
  1. the list names the route;
  2. HEAD's `GET /v1/version` answer reports the capability, either as a plain `boolean` field (not
     nullable) or as a features name: one in `VERSION_FEATURES` (`engine/src/maxd/api/routes.py`), or one
     the version route's `VersionOut(features=...)` adds beside them when the engine enables it (a constant
     such as `TEACH_FEATURE`, or a string literal). The schema types `features` as `list[str]`, so the gate
     reads the names from the engine source with `ast`, whatever condition adds them;
  3. the baseline engine does not report it: no field of that name on the tag's version answer and no such
     name in the tag's features, read the same way. If the old engine already reported it, it would say yes and then
     answer the route with 404.

A route no app calls is compatible for both pairs as well: the new app never sends it either. Such routes are
`NOT_CALLED` in `engine/scripts/decode_fixture_table.py`, each with its reason, read from HEAD, and
`engine/tests/unit/test_decode_fixture_table.py` scans every MaxKit source and fails when a client call site
builds one. When the app starts calling such a route, the route leaves `NOT_CALLED` and moves to
`guarded-routes.json` with its capability; a route in both fails the gate.

Any other case stays breaking and needs an API version bump. A listed route HEAD does not serve fails the
gate, so a typo cannot pass as a guard.

## Adding a route at the same API version

1. Add the capability in the engine model: a `bool` field on `VersionOut` with a default, or a new name
   in `VERSION_FEATURES`. The engine always sends the field, so `openapi.json` marks it required (task
   530); MaxKit decodes it as optional and lists it in `optional-response-fields.json` with its row check
   in `OptionalResponseFieldsTests`, which keeps adding it compatible.
2. Add the route's entry to `guarded-routes.json`.
3. Give the route one MaxKit client method. It takes the engine's `VersionOut` and calls
   `engine.require(...)` before it builds the request, which throws `EngineCapabilityMissing` without
   sending anything. Callers pass the version answer they already hold.
4. Add the route's case to `GuardedRoutesTests.call(for:)`. Per entry, that test calls the method with a
   version answer that lacks the capability (it must throw `EngineCapabilityMissing` naming it, with no
   request recorded) and with one that has it (the route must be requested). A listed route with no case
   fails the test.

Today the list names `GET` and `PUT /v1/schedules/hold` (`scheduler_hold`) and the five browser-teach
routes (`browser_teach`, listed only when teaching is enabled), which HEAD adds over `stable-20261214`;
`POST /v1/runs/{run_id}/resume` is added too and is in `NOT_CALLED`. The three owner-data routes
(`GET /v1/privacy`, `GET /v1/privacy/export`, `POST /v1/privacy/erase`, task 457) are listed with
`data_export`; the export is a download (`download(path:)`), which the call-site scan counts as a `GET`.
`GET /v1/runs/{run_id}/steps` (`activity_run_steps`, task 539) is listed for the Activity tab's run sheet.
Routes from before the list (`message_edit`, `attachments`, `conversation_change`) are
already in the baseline tag, so the gate does not ask for entries, and their guards still live in the
sessions rather than in the client methods.

## Residual risks

What the gate and the MaxKit test still cannot see:

- **Another caller.** The test proves the one client method. A second MaxKit method, or a raw request
  built inside MaxKit, that reaches the same route without the check is invisible. App targets cannot
  build requests themselves (`perform` is internal to MaxKit), so a bypass can only come from inside
  MaxKit.
- **A stale version answer.** The method trusts the `VersionOut` its caller passes. A session that cached
  the answer before the Mac's engine was rolled back to an older build, or before the device re-paired
  with another Mac, can call the route against an engine without it. The result is a 404 shown as an
  error, not corrupted data, but no test pins it.
- **A capability that lies.** The gate checks that the capability exists, not that the engine reports it
  only when the route works (for example a boolean left at a `True` default on a build where the route
  is switched off).
- **The new route's own schema.** It has no baseline, so its request and response are not compared. Shared
  components it changes are still compared on the routes that already used them.
- **Features read from source.** The feature names come from parsing `VERSION_FEATURES` and the one
  `VersionOut(features=...)` call at `FEATURES_SOURCE_PATH`. If either moves, or `features=` holds anything
  other than lists, stars, conditionals, `list(...)`, string literals and string constants, HEAD fails
  loudly (`test_head_features_are_what_the_engine_lists`). For a tag, an answer with `features` but no
  constant at that path also fails loudly. A name added to `features` somewhere else at runtime would be
  unseen.
- **Uncalled routes by source scan.** `NOT_CALLED` is proven by a regex over MaxKit's call sites
  (`.post, path: "v1/..."`). A request whose path is built some other way would not be seen.
- **The proof runs on a Mac.** `GuardedRoutesTests` runs in the apps CI job (`swift test`), not in the
  engine suite. A green engine run alone does not prove the guard.
- **Only routes.** Live socket messages behind a capability (`live_remote_input`), request fields
  (`goal_hierarchy`, `GUARDED_REQUEST_BOUNDS`) and response fields keep their own rules.
- **Name collisions.** A capability name the baseline already has as any field, even a non-boolean one,
  counts as reported. That is stricter than needed, but never unsafe.
