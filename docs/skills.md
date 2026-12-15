# Skills: save on approval, run on demand

**Status: proposed for lead approval (Task 236).** This note changes no behavior.
Implement the engine first after approval; Mac and iPhone composer and cards follow.
A skill is a named, reusable instruction, not a new tool or a permission grant.

## Proposal, storage and decision

The agent may propose one bounded, plain-text skill during an interactive owner chat:
an ASCII lowercase slug of 2–32 characters (letters, digits and internal hyphens), a
title of at most 80 characters, and instructions of at most 4 KiB in UTF-8. Reject
control characters except safe line breaks in instructions, reserved slugs, and
malformed fields. Reject proposals that include secrets, copied external content, or
instructions for unauthorized actions. Do not treat validation or model judgment as
the authority for any future effect.

Use SQLite, not files in the agent workspace or provider skill directories. Keep a
durable pending proposal with an opaque ID, exact text and digest, source conversation
and run, creation/expiry and decision state. Use an immutable approved revision with
a unique slug and an opaque ID; a draft is never in the runnable catalog. Bound pending
and saved counts, expire old pending records, and retain only minimal decision history
after decline or expiry. Do not store instruction text in diagnostics or push previews.

Show a dedicated **Save skill?** chat card with the exact slug, title and full plain-text
instructions, plus Save and Decline. Use an authenticated owner-device decision tied
to the proposal ID and digest. Use the existing confirmed local or paired owner-device
trust boundary; unpaired, pending, revoked, and run tokens cannot decide. No push action, generic reply, agent tool, or run-level
Allow can approve it. Save performs the one pending-to-approved transition and inserts
the revision transactionally. A duplicate decision returns the existing result; an
expired, mismatched, or conflicting one changes nothing. A slug collision leaves the
existing skill untouched. Save does not run the skill. Pending review survives run
completion and restart, not expiry or source-chat deletion.

## Edit, delete and interface copy

In a Mac or iPhone **Skills** list, the owner can open one skill and choose Edit or
Delete. Edit pre-fills its current title and instructions and shows the full new text
before an explicit **Save changes**. The slug stays fixed in the pilot. The authenticated
save requires the expected current revision; a transaction inserts a new immutable
revision and advances the catalog pointer. A stale save returns a conflict with both
draft and original skill intact. An already accepted run keeps its original revision;
an unaccepted stale draft needs review against the new one. The agent cannot update a
saved skill, even by proposing a duplicate slug.

Delete shows the name and asks once before changing anything. In one transaction, retire
the catalog entry, reserve its slug against reuse, and mark accepted but unstarted runs
stopped. Do not recall already dispatched work or rewrite chat history; the copy in the
original chat card follows chat retention, separately. Remove retired instruction bodies
when no active run still needs them, preserving only minimal identifiers and replay
outcomes. Repeated deletion is harmless; a stale deletion must not remove a new revision
unseen by the owner. Import/export, renaming and restores are not in the pilot.

Use shared Mac/iPhone localization keys. Keep the slash slug unchanged in either locale.

| Surface | English | Turkish |
| --- | --- | --- |
| Picker | Skills · No saved skills | Beceriler · Kayıtlı beceri yok |
| Proposal | Save skill? · Save skill · Decline | Beceri kaydedilsin mi? · Beceriyi kaydet · Reddet |
| Editor | Edit skill · Save changes · Cancel | Beceriyi düzenle · Değişiklikleri kaydet · Vazgeç |
| Delete | Delete skill? · Delete | Beceri silinsin mi? · Sil |
| Stale or missing | Skill changed. Review it before sending. · Skill is no longer available. | Beceri değişti. Göndermeden önce gözden geçir. · Bu beceri artık kullanılamıyor. |
| Literal text | Send as text | Metin olarak gönder |

## Listing and invocation

Typing `/` or an ASCII slug prefix opens a picker of saved slugs and titles. Filter
locally using the bounded, device-authenticated catalog, not one request per keystroke.
Selection fills an editable draft; only sending invokes. A pasted or typed exact
`/slug` followed by optional plain text uses the same composer path; a slash in message
prose or code is not an invocation. A bare slash is the picker, not a run. Show unknown,
removed, and changed skills as actionable errors with the draft intact. Provide an
explicit Send as text option for prose that starts with a slash; do not silently
reinterpret a failed invocation or dispatch its literal bytes to a command-aware CLI.
For that explicit choice, use the protected, feature-gated
`PUT /v1/conversations/{conversation_id}/literal-messages/{message_id}` with the
original message UUID. An engine without this route must leave the text in the
outbox for review, not retry it through the ordinary send route.

An edit uses the message-revision route, never the skills picker. A revision
beginning with a slash stays in the editor: that route also exists on engines
without the literal-input guarantee. Send the prose as a new message explicitly
using Send as text instead.

Discover support using the version response's optional features list (Task 453 rule,
no API version bump): missing or false support is unsupported, not a cue to guess.
Use distinct protected routes for the catalog, proposal review and an idempotent
typed invocation instead of new fields on a legacy message request that might silently
ignore them. Only an authenticated composer request can invoke; model output, tools,
schedule, memory, and browser content cannot. For a new invocation the admission
transaction also requires an owner conversation (`kind = 'chat'`, literal title, no scheduled
run), not an engine-generated conversation or a schedule's home chat; a proposal's source
message must come from the same kind of chat. The invocation sends the message UUID,
conversation, selected opaque skill ID and observed revision, plus ordinary user text.
Check existing UUID/request identity first. An identical replay returns its original run
even after the catalog changes; conflicting request reuse returns a typed error.
The outbox stores the typed request, never just the slash text, and does not downgrade
to a legacy route on retry. In the existing message/run admission transaction, check the selected active revision,
persist the visible owner message and pinned skill reference, and enqueue once. Never
resolve again by slug on restart. Removal refuses new invocations and cancels queued
ones that have not started; it does not claim to recall a running action. Explicit
cancellation or stale-version failure must be visible to the owner.

Before provider dispatch, the engine constructs a labeled user-input block from the
approved text and the owner's optional words. It neither puts raw leading slash syntax
on the provider wire nor uses the text as arguments, a path, or a CLI option. Preserve
the visible slash message in chat and attach the resolved instructions to that turn only,
not to unrelated subsequent messages or scheduled work. A queued skill run is never taken
into a running reply as a steering note: the steering claim stops before it, so it and every
later message start as their own turns, in order. At the final command-aware CLI
boundary, a fixed engine-generated non-command envelope must also handle slash-leading
prose from legacy and queued inputs. Do not rely on stdin, argv flags or empty setting
sources alone to establish that native slash execution is blocked.
Test the actual adapter payload, including after reconnect/recovery and any session
resume. Offer this capability only for an explicitly reviewed supported provider path;
the pilot starts with the existing Claude subscription interactive path. No provider
fallback on unsupported configuration, including OpenCode Go.

## What a saved skill cannot do

- It cannot install files or code, execute scripts, expand templates, load paths or URLs,
  register tools, change system prompts, turn into a schedule, or invoke another skill.
- It gets no tools or access merely by being saved. A supported interactive run treats
  the expanded skill as the owner's message, never as system instructions, and uses the
  normal engine-owned tool registry, current policy, existing approvals and data limits.
  Provider-native commands and any unmediated execution path stay unavailable; if a path
  cannot enforce those restrictions for a skill run, do not enable skills there.
- If the text instructs Max to bypass a gate, Max ignores that instruction; the engine
  resolves each requested action and its target independently of model text and checks
  policy at dispatch. A skill cannot bypass Block or reuse its Save decision to send, delete,
  share, grant access, spend, or reach restricted data. Engine defenses remain necessary
  even if stored text asks for something different. For the pilot, do not propose a skill
  from an outside-data run; the engine, not the model, enforces provenance. Skill output
  cannot be used to establish privileged or offensive workflows.

## Acceptance and independent review

The independent review supports this design only with exact-content owner review, durable
persistence separate from the existing run-bound approvals, and server-side invocation
and provider guards. The existing message/run transaction is the right place for revision
pinning and replay handling. Approval does not certify trust or widen the tool allowlist.

On disposable SQLite, prove no save without review, exact-once concurrent Save, decline,
expiry and restart, slug collision, stale edit/delete, localized UI keys, and no secrets or raw text in diagnostics. Assert an
unpaired or revoked device cannot decide or invoke, and that unaffected old clients
remain compatible. Cover unknown, duplicate and changed invocations, queued removal,
crash replay, older engine after discovery, and no execution from non-owner inputs.
Capture CLI stdin and argv on empty history, resumed/queued turns, refused or reserved
commands, and input with leading spaces or a BOM; assert no provider command is reached. Use synthetic ordinary prompts to show policy remains effective when saved text
requests more access. Review the capability check and old-engine refusal before app work.

## Engine pilot rollout gate

The engine implementation is exercised only through an explicit in-process test harness.
Starting Max normally, including with test mode set in the environment, does not advertise
`skills`, register the device routes or expose the proposal tool to a live model. Before
turning it on, integrate the production features list (Task 453), wire verified run
provenance to the proposal tool, and make all proposal-capable sessions private from their
first provider byte. Verify native CLI behavior with inert prompts on a test Mac; the
offline adapter tests capture exact input but do not validate the native parser.

The current engine sends no finished-reply push for an interactive chat. Do not add a
preview containing a skill body or model-echoed skill content if interactive pushes are
added later. The assistant's ordinary chat reply remains in the transcript.

## Local import preview

`maxd --preview-skill-import /path/to/SKILL.md` reads only the selected regular file
and exits without starting Max or opening its store. This first importer accepts a
UTF-8 Markdown file up to 8 KiB: `---` fences around one `name:` (a Max skill slug)
and one single-line `description:` (up to 256 characters), followed by plain-text
instructions of at most 4 KiB. Metadata values are literal text or JSON double-quoted
strings; extra fields, YAML constructs, non-text input and links are refused.
The JSON preview shows the slug, description and original file size, not the
instructions. It does not import, save or run the skill, and no content reaches a model.
An apply path is separate from preview and is not part of this command.
