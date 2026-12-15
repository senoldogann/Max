# Initiative lifecycle

**Planned, Task 242.** This is the lifecycle and diagnostics companion to
[Initiative](initiative.md), not instructions to enable it.

## Durable transitions

A plan has at most one current launcher run ID. A delivery row (when present) is
keyed by plan ID and records the relevant run separately; never infer resumability
from a null message ID, nullable run ID, or terminal run status alone.

| Event / delivery outcome | Plan state | Current run ID and next step |
| --- | --- | --- |
| Valid capture, or admission waits for time/capacity without a result | pending | Null. No verdict; claim only when eligible. |
| Launcher commits claim | claimed | Set to the new run ID in the claim transaction. Only that run/epoch can commit evidence. |
| Natural finish; publication is deferred with valid evidence | pending | Retain terminal run ID. Persist the typed verdict, evidence, checked time, deadline and generation in the terminal write. Recheck publication only; never claim it for another search. |
| Natural finish; silent verdict or unsupported evidence | completed | Retain terminal run ID; no message, no retry. If decided before admission, ID remains null. |
| Policy blocked or backend refuses after claim | completed | Retain terminal run ID; `blocked`, no message or retry. Before capture, a refusal creates no plan. A later policy revocation instead uses cancellation. |
| Provider failure, timeout or exhausted quota with no permitted defer | completed | Retain terminal run ID if one exists; `failed`, no message or retry. This is not a restart-interrupted claim. |
| Eligible result is committed | completed | Retain terminal run ID, `delivered`; delivery row and assistant message are written together. |
| Latest useful instant passes or deferred evidence becomes stale | expired | Retain any run ID for audit, clear intermediate evidence; no new search or message. A live run, if present, is stopped. |
| Owner cancels, Off, Stop Everything, source invalidation or policy revocation | cancelled | Retain any run ID for stopping/audit; increment epoch, clear unpublished evidence. A row already delivered is unchanged. |
| Restart finds interrupted claim, without a committed verdict/message | pending or expired | Only an otherwise eligible claim interrupted by shutdown/crash may reclaim once. End the old run, bump epoch and clear the plan run ID when returning to pending. If no longer useful, expire; if retry allowance is exhausted without expiry, complete as failed. |

Use the same transaction for the natural terminal run write and its deferred verdict
or its delivered/silent outcome. Restart routes only a `deferred` delivery with
a terminal run, matching plan/run/epoch/generation and fresh evidence to the publication
queue. A claimed row with no committed verdict may reclaim only when the old run
was interrupted by shutdown or left nonterminal by a crash; recover that old row
before reclaim. An ordinary terminal failure never reclaims. A terminal success without
a matching commit is inconsistent: finish silently and log the state, not the content.
A settled plan cannot re-enter either queue.

Put non-run rechecks, defers and restart reconciliation in a launcher-owned
`InitiativeCoordinator`, not detached callbacks. Start it only with the release gate
open. At lifespan startup reconcile interrupted claims, cancellation and pending
fresh results before `resume_queue()`; reconciliation updates durable state but
doesn't perform research or publish before the queues resume. The coordinator owns
one event/deadline worker. Every admitted claim/publication is a registered child
(similar to `_stop_alls`), calls `refuse_when_closing()` under the launcher admission
gate before dispatch, and retains epoch, generation, and policy checks in the store.
At `close()`, set closing first, cancel and await waits/workers, and drain the
registered children and stop finalizers. A final SQLite write already entered is
shielded and joined as a registered child until commit or rollback; close does not
permit a new claim or publish and never returns while a final write can still land.
A deferred verdict survives via its plan/delivery rows, not a sleeping task or a
repeat provider call. Recheck its destination, generation, freshness and quota on wake.

## Tool steps and owner-facing labels

Classify both tools explicitly in `TOOL_STEP_TOOLS` and the Activity action map.
`initiative_search` maps to the existing `web_search` step kind, with timing and
existing closed outcome/reason values. It has no target, query, result, URL, argument
text or identifier copied from the model. `initiative_verdict` maps to no step or
Activity action: it is part of the answer, not another action. No verdict payload is
written to the run journal. These run events are internal; the Initiative Activity
projection does not open or expose a general run-event link. Tests cover success and
refusal, both explicit classifications, and absence of sensitive content or new enums
in API 3 Activity.

Use “Recent preparations” under Initiative, newest update first, not a list of tools.
Label rows Planned for pending work, Checking for claimed work, Waiting to share for
a deferred result, Shared for delivered, Not shared for silent/blocked/failed,
Expired for expired, and Cancelled for cancelled. Show time and a localized one-line
reason, never query text or raw provider errors. Empty state: “No preparations yet.”
An unknown future code has a generic label and no extra action. Opening settings fans
out no new route calls when capability is absent; the live switch is hidden then.

## Reading the local shadow pilot

Add a read-only local engine command, `maxd --initiative-shadow-report`, for the
owner or a lead the owner explicitly authorizes on that Mac. No device API, tool,
push or remote export. With the startup pilot flag off the command refuses; with it
on it uses the standard owner data directory, opens the existing store read-only, and
returns no more than the latest 100 rows within seven days. It does not initialize or
migrate a missing store, enable the rollout gate, or create a row. Its columns are
would-have-planned time, validated public query or null, typed shadow verdict and
silence reason; no raw user input, source IDs, evidence, attachment content or run
traces. Test the bounded read, missing store and disabled flag with a throwaway DB.
