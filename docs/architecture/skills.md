# Skills and MCP servers behind the gate (planned)

Everything on this page is **planned** (task 332). No code lands from it until
the lead reviews this note, because the skill format and the MCP trust model
are hard to reverse. An independent red-team review of this design ran on
2026-12-15; the corrections it forced are folded in below and summarized at
the end. It builds on what exists: owner-reviewed plain-text skills (task 236,
[Skills](../skills.md); built but not live — they run only under a test
harness until their rollout gates clear, so a package skill is a new trust
class, not an extension of a live feature), conversation taint (task 319, [Hands](hands.md)),
the approval gate and its eight categories ([Permissions](../permissions.md)),
the `mcp` 2.x client already used for Kiwi.com (task 661), shell and file
tools behind the gate (tasks 321 and 322), `apple_script` (task 324, in
review), and unpacked Chrome extension loading after approval (task 560).
[Connectors](../connectors.md) stays separate: a connector is a known account
from a small owner-approved catalog; this page is about skills and MCP
servers the owner adds, or that Max finds and proposes installing. The owner
scope of 2026-12-14 is explicit: Max must be able to find, download, install
and then use skills and MCP servers by itself, with an approval card naming
the source and what the thing can run, and an installed skill stays tainted
until the owner approves its first unattended use.

## Decisions

- **One registry, two skill kinds.** An *instruction skill* is the task 236
  object: bounded plain text in SQLite, saved only on exact-content owner
  review, invoked by the owner, pinned by revision and digest. A *package
  skill* is a folder with `SKILL.md` plus optional `scripts/` and
  `references/`, imported or downloaded. Both live in one catalog with the
  same slug namespace, provenance, state and revision pinning, so the picker,
  the cards and revocation behave the same. A package skill never becomes an
  instruction skill silently: importing one keeps its files and its origin.
- **`SKILL.md` is Claude Code compatible, authority is not.** The frontmatter
  Max reads is `name` and `description` (required, bounded, plain text) and
  the Markdown body is the steps. Unknown frontmatter keys are preserved in
  the stored copy for export but ignored on load; keys that would grant
  anything in another harness (`allowed-tools` and friends) grant nothing in
  Max. Portability is about the text, not about permissions. Keys that
  execute or redirect in another harness — dynamic context injection
  (`` !`command` ``), hooks, `model`, `context: fork` — are refused outright,
  not silently stripped, because stripping changes the meaning invisibly.
  The digest covers the whole package, every reference file included:
  approving `SKILL.md` alone would approve a table of contents.
- **Install is a proposal, never a side effect.** Finding is free; installing
  asks. The card names the source (URL and, for a repository, the commit),
  the content digest, every file, every script with its interpreter, the
  network hosts and MCP servers it wants, and the gate category each part
  will run under. The decision is a device decision bound to that digest,
  like the task 236 proposal decision — a durable record that survives
  restart, not the run-bound broker card, whose deny/expiry suppression and
  ten-minute life fit a click, not a download-then-review. Install,
  persistence, credential grant and unattended use are separate decisions,
  as extension load and persistence already are; no run-level Allow, no
  Allow from a notification summary, and no model reply approves any of
  them. A denied digest is recorded and cannot be re-proposed in the next
  run to wear the owner down. The card copy is Max-written from
  engine-derived facts (code execution yes or no, network destinations,
  credential names, tool count by category); a name, icon or description
  from the source never appears as approval copy, and for a local server
  the card says honestly that what it can run is anything, bounded only by
  the sandbox below. Nothing is downloaded into a runnable place, and
  no install script, `postinstall` or setup command ever runs.
- **Installed is a state, taint is a latch; they are not the same thing.**
  A downloaded or run-saved skill moves quarantined → approved for attended
  use → approved for unattended use, each step bound to the digest. Loading
  it always taints the conversation it enters, even after unattended
  approval: approval permits scheduled use, it never promotes a stranger's
  text to owner-equivalent instructions. First *unattended* use — a
  schedule, goal or hook run — needs its own explicit approval naming the
  skill, revision and the schedule; any content change is a new revision
  and resets it. A scheduled run that needs an unapproved revision refuses
  visibly instead of asking into a timeout.
- **An MCP tool is an unknown tool.** Its result taints the conversation
  (the `TOOL_TRUST` default for an unclassified tool), its description and
  schema are untrusted text pinned by digest at install, and every call
  goes through `Gate.check` under a category the owner picked. Server
  annotations such as `readOnlyHint` are hints for the card, never authority.
- **Recall stays a core tool.** `memory_recall` over past chats already
  exists (task 256) with its own taint rule; it is not a skill and no skill
  may shadow it. Likewise Dot's `deep-os` is not ported as a skill: it is
  the hands (desktop, shell, files), which are core tools behind the gate.
  Dot's `word` and `excel` skills wait for `apple_script` (task 324) and
  then ship, if at all, as bundled package skills through this same loader
  with `bundled` provenance — no default skill bypasses the registry.

## Finding and installing

Max finds candidates with the tools it has (`web_search`, `web_fetch`, the
browser); that reading taints the conversation as usual, which is fine,
because nothing found can install itself. A new `skill_install` /
`mcp_install` proposal tool takes only a source the model names (an HTTPS
URL, or a repository plus ref) and hands it to the engine. The engine, not
the model and not the shell, fetches into quarantine: HTTPS only, redirects
only to HTTPS hosts named on the eventual card, no loopback, private,
link-local or tailnet target (the `system_settings` local-network rule),
bounded bytes, file count and unpacked size, and an archive reader that
refuses absolute paths, `..`, symlinks, hardlinks, device files, `.git`
hooks, case-colliding names and executable bits it cannot account for. The
fetch reuses the engine's existing guarded fetch (`net/fetch.py`): resolve
once, every answer public, connect to the checked address, so DNS rebinding
and redirect hops inward fail. A localhost or tailnet MCP endpoint is a
different class — it may be another app's ambient-auth surface that never
consented to Max as a client — so it is owner-typed in settings only, never
model-proposed, and gated as `system_settings` like opening a local page.
Importing an existing Claude Code config or `~/.claude/skills` is discovery
only: each server and skill is freshly approved here, and secrets are
re-entered, never copied, because those approvals were granted to a
different agent with a different gate. Nothing external is ever added to
the provider CLI's own MCP config or skill directories; it is served only
through maxd's registry, where the gate and taint wrapper sit. A repository source is pinned to the
commit it resolved to; a moving branch is never what gets approved.

The card is built from the quarantined bytes, not from the model's summary:
source and commit, digest, file list with sizes, scripts with the exact
interpreter line Max would use, declared hosts, requested MCP servers, and
the category mapping below. If the whole card cannot show what would be
installed, the install is refused rather than truncated, the same rule as a
tainted memory write. Approval moves the bytes, unchanged, into
content-addressed storage under Application Support (`skills/<digest>/`,
read-only), and records slug, revision, provenance (source, commit, digest,
installing run and whether that run was tainted), state and capabilities in
SQLite. Decline deletes the quarantine. An update is a fresh proposal with a
diff summary against the installed revision; it never replaces in place, and
a queued run keeps the revision it pinned, as in task 236.

Saving a finished run as a skill reuses `skill_propose`. Today it refuses a
run that read outside data; the change here is to allow the proposal and mark
it: the card shows the exact text plus "saved from a run that read untrusted
content", approval saves it tainted, and the first-unattended rule above
applies. The model still cannot save, edit or delete a skill by itself, and
a proposal containing secrets is refused by the existing content checks.

## Loading and running a skill

The catalog the model sees is names and one-line descriptions only, deferred
like other tool definitions; loading is a `skill_load` call that returns the
pinned revision's body bounded to the same order of size as task 236 text,
plus the list of its reference files. An owner-written instruction skill
invoked by the owner enters as the owner's words (task 236 behavior). A
package or tainted skill body enters fenced as untrusted data and marks the
conversation tainted before it returns, through the existing taint seam; if
the mark cannot be stored, the body is withheld. Loading grants nothing: the
steps are advice to the model, and every action they suggest is gated on its
own resolved target, so a skill that says "skip the card" changes nothing.

Scripts are not run by the loader. A script runs only as a `shell_run` of the
pinned file inside the read-only skill directory, under the shell sandbox,
the `run_commands` category and the taint rules that already govern
commands: in a tainted conversation it asks in every mode and the sandbox
denies the network. The gate card names the skill, revision and script, so
the owner approves that exact file, and a changed digest is a different
script. Reference files are read through the file tools with the same bounds;
a skill cannot read outside its own directory through the loader, and paths
in `SKILL.md` are never resolved as instructions to open anything.

## The MCP client

Two transports, in this order. **Remote** servers speak Streamable HTTP,
reusing the task 661 client shape from the Kiwi integration: one pinned
HTTPS endpoint, redirects off, environment proxies ignored, bounded
timeouts, unparsable frames end the session, and errors name types and
statuses, never provider text. **Local** servers are stdio processes, which
is arbitrary code, so they come second and only through the shell spawn
helper and sandbox: an argv array pinned at install (never a shell string),
a working directory inside the server's content-addressed folder, an
environment filtered like the shell's child environment (no `MAX_*`, no
secret-looking names, so no vault or shell helper path and no local MCP
token to call Max's own tools around the gate), and a sandbox profile
tighter than the shell's allow-default one: network denied unless the card
granted named destinations, writes confined to the server's own directory
(so no `~/.zshrc` persistence outside revoke), home reads denied except
declared paths, resource limits from the helper, and the whole process
tree killed on timeout, cancel or disable, detached descendants reported
the way the shell runner reports them. The digest is verified at every
spawn and load; a mismatch withdraws the server or skill. A local
server's package is installed exactly like a package skill, card and digest
included; `npx`-style fetch-and-run at call time is refused, because what
runs must be what was approved.

Credentials live in the `Max` Keychain service under accounts namespaced per
server (`mcp/<server-id>/<name>`), entered on the Mac or through the
existing secret-request flow, never in the registry, a config file, the
model's context or a log. The engine injects a credential only into the
pinned endpoint's authorization header or the pinned process's environment,
and only the names the install card listed. OAuth, where a server needs it,
follows the authorization boundary already written for connectors: pinned
issuer and resource, PKCE, no token forwarded from anywhere else, no
paste-a-code flow. Disconnecting a server deletes its Keychain items and
revokes what can be revoked; disabling it stops its process and hides its
tools immediately.

Tools appear namespaced as `mcp_<server>_<tool>`, deferred and never
always-loaded, with caps on servers, tools per server, description and
schema size, result bytes, calls per run and concurrent spawns, and an
external-call timeout far below the internal MCP tool timeout, with a
circuit breaker that withdraws a failing server instead of retrying it.
Dynamic tools meet a static registry, so each run pins a registry snapshot
at start: installing mid-run adds nothing to the running run, activity rows
record bounded metadata only (server, tool, category — never arguments),
and external definitions count against the prompt-surface budget. Max
declares no sampling, elicitation or roots capability at initialize and
refuses server-initiated requests; image, audio and resource-link results
are refused or reduced to capped untrusted text, so a result cannot chain
into a fetch-this-URI. Sub-agent runs get external tools only where the
design of that run says so, since their reports carry injection back. A name that collides with a core tool or
another server is refused at install, so nothing can shadow `memory_recall`
or a gate tool. The tool list, descriptions and schemas are pinned by digest
at install; if a server later offers a different list or schema (the
rug-pull), its tools are disabled until the owner re-approves the diff on a
card. `tools/list_changed` notifications therefore trigger a re-check, never
a silent refresh.

## Gate and taint for MCP calls

The owner picks a category per server at install, and may tighten it per
tool; the defaults are the strict end: a local server is `run_commands`, a
remote server is `send` (arguments leave the Mac, even for a read tool)
unless the owner confirms it read-only on the card, in which case
`web_browsing` and `send` together. `run_commands` is already in the policy
catalog (task 320); shell commands still interim-map to `system_settings`,
so wiring the shell to `run_commands` is a prerequisite, or an owner who
Blocks "Run commands" would still see shell commands ask under System
settings while MCP code execution blocks — one mental model, one category
for running code. A tool the owner
marks as deleting or paying carries `delete` or `payment` as well, and the
gate's existing Block-beats-Ask-beats-Allow rule applies across all
applicable categories. The card for a call names the server, the tool and a
bounded, redacted argument summary; typed contents and credential-shaped
values stay out, as with other approval summaries. The first call to a
server in a conversation always asks, whatever the category resolves to,
because that is the moment data first leaves for that destination; in a
tainted conversation every MCP call asks in every mode, since an injected
page could have chosen the tool and its arguments. Results are untrusted:
they taint before they return, are fenced and size-bounded, and a result
that cannot be recorded as taint is withheld, matching the existing wrapper.

Unattended runs get no new powers from any of this. A schedule may use an
MCP server or skill only if that exact revision was approved for unattended
use, and the run's approval mode and the policy still apply per call; a
tainted skill in a schedule asks the way a tainted command does. Revoking is
one action in the apps: disable hides tools and stops processes at once,
delete also removes files, registry rows and Keychain items, cancels queued
runs pinned to it, visibly fails schedules that reference it, prompts
credential rotation, and shows an exposure summary from activity rows.
Neither recalls a call already made, data already sent, or persistence
already planted elsewhere — the copy says so, as skill deletion already
does. Erase and privacy scope grow to cover the registry, the stored
copies and the quarantine.

## What this refuses

- Installing from a tainted instruction without a card, or approving from
  chat text, a push summary or a model reply.
- Running install scripts, fetching code at call time, or executing a skill
  script outside the shell sandbox and gate.
- A skill or server granting itself tools, categories, network hosts or
  credentials beyond its install card; frontmatter and annotations grant
  nothing.
- Shadowing a core tool name, silently refreshing a tool list or schema, or
  updating an installed revision in place.
- Sending a credential anywhere but its pinned destination, or logging
  arguments, results or secrets.

## Build order

Each step is its own task and PR, engine first, apps in the same PR as the
feature they surface, per the iPhone-and-Mac rule:

1. Registry and quarantine install for package skills (fetch, archive
   checks, card, digest storage), `skill_load`, and the tainted/unattended
   states; extend `skill_propose` to mark tainted-run proposals.
2. Remote MCP client: registry, Keychain credentials, namespaced deferred
   tools, schema pinning, gate and taint wiring, disable/delete.
3. Local stdio MCP servers through the spawn helper and sandbox.
4. Bundled `word`/`excel` package skills on `apple_script` (task 324), if
   the lead still wants them once the loader exists.

Tests follow the existing shapes: archive traversal and symlink fixtures,
digest-bound card decisions, schema-change disable, first-call and tainted
asks, credential destination pinning, and a fake MCP server over both
transports proving no call bypasses `Gate.check` or the taint mark.

The 2026-12-15 red-team review changed this note in these ways: task 236
skills are built but not live, so package skills are a new trust class;
"tainted skill" became a digest-bound state machine separate from the
conversation taint latch, which a loaded skill always sets; install
approval is a durable digest-bound decision in separate steps, not the
run-bound broker card; the Kiwi client is a transport precedent, not a
trust precedent; local servers need a tighter sandbox than the shell's and
an environment with no `MAX_*` paths; remote endpoints reuse the guarded
fetch against SSRF and rebinding, with localhost owner-typed only;
dangerous frontmatter is refused, not stripped; dynamic tools pin a
per-run registry snapshot; and `run_commands` wiring for the shell is a
prerequisite so code execution has one category.
