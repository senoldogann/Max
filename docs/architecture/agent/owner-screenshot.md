# Returning a Mac screenshot to the owner (task 917, planned)

**Not enabled.** No Mac screenshot tool is registered. Max tells the main agent and workers
that shell commands have no Screen Recording, Accessibility or Automation grants. A shell failure does not
diagnose Max. Do not retry with a script, send the owner to Settings or recommend restarting Max
on that evidence. An app read is not a screenshot. When the Mac's Screen Recording preflight
actually fails, the permission is **System Settings → Privacy & Security → Screen & System Audio
Recording → Max**, not the launcher. A generic capture error gives no such advice.

## Before registration

1. **One request, one still.** Bind one capture and its exact target to the authenticated current
   owner message that explicitly requests it, in the current private chat on Mac or iPhone; require
   the existing approval card only when the configured policy is Ask. Bind the request to the
   initiating message, run, chat, session and target identity, and consume it once, before capture.
   The model cannot supply this binding, and replayed, edited or background requests never qualify.
   A general desktop grant, recording preflight and a provider tool call alone do not prove the
   owner asked. Do not change any approval mode.
2. **Limit the request.** Only the main agent for that live owner turn may use
   `desktop_screenshot`. Refuse schedules, hooks, background tasks, skills, workers and replay.
   A resumed turn needs fresh consent. Accept only an optional validated running app (its focused
   window) or a display identity, never both. Reject paths, commands, PIDs, addresses and extra
   fields. Omission means the main display, not an arbitrary window. Never broaden a failed target.
3. **Prove isolation first.** Start with a single-window fixture using the
   [existing native isolation checks](../desktop.md). Resolve the actual app, process, window and
   generation before approval, then check them again at capture and before publication. Require
   `desktop_control` and every applicable desktop read floor, including Mail and Messages. Enforce
   hard refusals, screen readiness, owner handoff, pointer hiding, protected surfaces and fills.
   Refuse ambiguity, cancellation, changed focus or policy, or an incomplete check. Treat screen
   content as untrusted like `desktop_look`; never trust it as instructions. No OCR or transfer to a
   provider. No Live frame reuse. Display capture needs separate proof for **every** visible
   surface, including overlapping windows and notifications. Until then, refuse display requests,
   including the default. Do not silently substitute an app or a browser tab.
4. **Publish only at successful reply commit.** Hold one bounded metadata-free image privately,
   without an attachment ID exposed to clients. Check run, chat, consent, session and policy again
   before publication. Insert the ordinary image attachment bound to the exact assistant message
   inside the winning reply transaction. Enforce image, message and store limits. Discard on stop,
   stale target, failure, rollback or loss of authority. No public links, logs, notifications with
   pixels, or paths in the tool result. Return only a fixed status to the model; no image block or
   preview. A later model turn gets at most the ordinary history stub.

Do not stage via `DrawnImageStore.save`: drawings are intentionally listed in Library even before
claim, and a stopped run still delivers its drawings. That lifecycle is correct for drawings, not
private screen pixels. Reuse the chat attachment and Library readers **after** committing.

## Release evidence

- Offline: prove a denied, stale, duplicated or cancelled request leaves no capture or publication
  as applicable. Race Stop, revocation and chat changes against a synthetic capture and its commit.
  Assert a single message attachment and Library entry, and no bytes in provider inputs or logs.
- On a disposable Mac: overlap two synthetic windows, test missing grants, protected content and
  target replacement. Verify the paired iPhone and Mac receive only the approved synthetic image.
- Once the capability is served, promote the planned first-call case in `tests/support/evals/cases.py`
  and its prompt guidance together. A scorer test is not a live model or native capture result.
