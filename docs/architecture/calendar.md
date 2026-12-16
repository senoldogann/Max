# Calendar and reminders (EventKit)

Max reads the Mac's own Calendar and Reminders and adds to them through EventKit, never through
AppleScript or a window. `maxd/calendar/logic.py` holds the pure rules, `maxd/calendar/adapter.py`
is the only module that touches EventKit, and `maxd/agent/tools/calendar.py` is the tool surface the
model sees.

This page is the design of the write half (task 441). The read half (task 286, PR #307) shipped
`calendar_events` and `reminders_list`.

## The four tools

| Tool | Arguments | Effect |
| --- | --- | --- |
| `calendar_events` | `from`, `to` | Reads events in a window. Read-only. |
| `reminders_list` | none | Reads open reminders, soonest due first. Read-only. |
| `calendar_create_event` | `title`, `start`, optional `end`, `all_day`, `location`, `calendar` | Adds one event. |
| `reminders_create` | `title`, optional `due`, `list` | Adds one reminder. |

Dates and times are ISO: `2026-12-17` reads as local midnight in the owner's zone and
`2026-12-17T15:00` as that wall time, the same rule as the read tools, so "Thursday at 3" arrives as
`2026-12-17T15:00`. `end` is optional because the owner's words rarely carry one: a timed event
without an end lasts one hour, an all-day one covers its day. An event may not last over the same
366 days the read tools cap a window at. "The owner's zone" is the Mac's named IANA zone
(`TZ`, else `/etc/localtime`), never today's UTC offset: a moment on the other side of a
daylight-saving change has a different offset, and reading it with today's lands it an hour off
(review-429).

A calendar or list name is optional, matched case-insensitively against the owner's own names; with
no name the Mac's default calendar or list for new items is used. A name that matches nothing
writes nothing and says so, rather than silently landing in the default.

Change and delete are **not** built. Both need a way to identify the right event among the owner's
own recurring ones and a delete card of their own; the task allowed them optionally, and a wrong
delete is the expensive mistake. The adapter keeps one `remove` for the Mac tests to clean up what
they created.

## The approval category

A write is gated as **`system_settings`**, reusing an existing category (no new one, per the task
and docs/permissions.md):

- It is the one category that already means "Max changes this Mac's own state through an OS
  framework": a System Settings mutation, Return in a terminal, a SOUL.md write, a local-network
  page. A calendar entry is the owner's data on the Mac, changed through EventKit, outside any web
  page or app window.
- `send` is about handing something to other people; `delete` is destruction; `memory` is Max's own
  files; `web_browsing` and `desktop_control` are channels, not data. None of them describes adding
  an event.
- The effects follow the existing rules without a special case: Inherit asks under Ask Risky and
  allows under Full Auto, an explicit Ask asks in every mode, a Block refuses without a card, and
  an unreadable policy fails closed.
- After a chat has read untrusted text (tainted), a write asks in every mode, Full Auto included (except while Never ask is on ([never-ask.md](../never-ask.md))),
  and a Block still refuses it (lead decision on review-429): the words asking for the event may be
  someone else's. The conversation's taint latch decides, as for the shell: a chat that has read
  nothing outside, or only the owner's own words, writes under the owner's mode as usual.

Reads stay uncategorised, exactly as today: `calendar_events` and `reminders_list` are owner data
Max already shows, and a Block on System settings does not take them away.

The trade-off is the row's word. The owner reads "System settings / Sistem ayarları" and may not
guess that calendar writes are in it, which is why the category row's coverage text in
docs/permissions.md names them. If that reading is wrong, `send` is the one-line alternative in
`ApprovalGate._tool_category`, and the card copy does not change.

## The card

The card is its own kind, because the generic question for the category ("Allow Max to change
system settings?") would misdescribe the action:

- Event: **"Allow Max to add “Dentist” to your calendar?"** /
  "Max, takvimine “Dentist” etkinliğini eklesin mi?" with rows When (`2026-12-17 15:00-16:00`,
  `2026-12-17 all day`, or `2026-12-17 to 2026-12-19 all day` for a multi-day all-day event),
  Location (when one was given), Calendar (the name asked for), and the category row.
- Reminder: **"Allow Max to add “Buy milk” to your reminders?"** /
  "Max, anımsatıcılarına “Buy milk” eklesin mi?" with a When row when a due date
  was given and a List row when a list was named.

Only values reach the card: the title is cleaned and shown whole, up to the 200 characters the tool
accepts, and the When
string is built by the engine from the resolved instants, never from the model's words. An older
app that does not know the kind yet reads it as the generic category question, with the same rows
and the same Deny, so nothing breaks before the app catches up. `icon` and `title_key` are open
response fields (`open-response-fields.json`), so the two kinds and the calendar icon keep the API
version at 3; the app reads the kind through the same catalog as every other card.

## EventKit details

- The store is created per call on the calling thread and the call runs under `asyncio.to_thread`
  with a timeout, as for reads, so the loop never waits on a permission prompt or a save.
- The event or reminder is built, saved, then read back through the adapter, and the tool reports
  what EventKit holds, not what it was asked for.
- A save that fails raises `CalendarUnavailable` with EventKit's own reason; a missing grant raises
  `CalendarAccessError` naming the Settings pane; an unknown calendar raises `CalendarTargetMissing`
  before anything is written.
- A timed-out save may still have committed, so the model is told to check Calendar before trying
  again rather than retrying blind.
- Results come back inside the same nonce fence as the reads: a calendar name on a shared calendar
  and an event title can carry other people's words.

## Checks

- `tests/unit/test_calendar.py`: the pure rules (parsing, defaults, all-day, bad ranges, titles,
  card and result wording), and `tests/unit/test_calendar_tools.py`: both handlers over a fake
  reader and writer, including the refused and missing-object paths.
- `tests/integration/test_calendar_policy.py`: the real gate and policy store — a Block refuses
  without a card and writes nothing, an Ask asks with the card above, Inherit follows the run's
  mode.
- `tests/integration/test_calendar_mac.py` (`-m mac`): on a granted Mac, create an event and a
  reminder through the real tools, read the saved values back, then remove them.
- The live check is the owner's: ask Max "put dentist on Thursday at 3" in a chat, approve the
  card, and look at Calendar.
