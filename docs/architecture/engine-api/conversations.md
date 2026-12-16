# Max architecture: engine and API: conversations

Part of [Max architecture: engine and API](../engine-api.md).

## Engine (maxd)

- `GET /v1/conversations` lists chats with at least one message by last message time,
  with a display title (null when the chat has neither a name nor a first user message, so the apps show their own localized placeholder),
  last-message preview, and `origin` (`chat` or `scheduled`, mapped from the conversation's stored
  `kind` — `chat`, `schedule` or `engine`, set at creation and never changed by the runs inside it;
  each scheduled slot gets its own conversation). Engine conversations (the one ideas and the one
  memory-tidy conversation each job kind reuses) are not listed; their Activity rows open them by id.
  A chat the owner opened but never sent in
  is not listed: the apps create the conversation on the first send. A scheduled conversation has no
  stored title, so the list shows the schedule's prompt as its display title; when there is no prompt left
  the apps show their localized "Scheduled work" for a `scheduled` origin. A stored "Scheduled work" from
  before this change reads as no title. On a cold connect the apps open the
  newest `chat`-origin conversation, never a scheduled run's, which still opens from Feed. Its optional `query`
  matches chat names and messages case-insensitively. Conversation responses require a `title_kind`:
  `literal` preserves owner titles, `ideas` and `memory_tidy` use the apps' catalog. The English title
  remains on the wire. Renaming a chat makes its title literal; migration does not guess the
  provenance of older stored titles. Optional `text_kind` on history and `preview_kind` on the chat
  list identify the original Ideas prompt, its fixed completion line, and the memory tidy prompt.
  They are read-time hints, not stored fields. The apps localize them without changing raw
  `text` or `preview`, and do not infer them from later messages or literal chats. The tidy prompt
  shows a short label rather than internal instructions; neither that label nor the history contains
  memory contents. A new hint the app does not know reads as unknown, while an omitted hint leaves
  the literal text alone.
  `PATCH /v1/conversations/{conversation_id}` takes a new `title`, a new `approval_mode` (`full_auto` or
  `ask_risky`), or both, without changing the chat's last activity. `GET /v1/conversations/{conversation_id}`
  returns one conversation as the list shows it, even before its first message, so an app opening a chat reads
  its approval mode alongside its messages instead of fetching the whole list.
  `GET /v1/conversations/{conversation_id}/change` returns `{change_token}`, an opaque token derived from the
  chat's messages and runs that moves when a message lands or a run is claimed or finishes (404 for a chat that
  no longer exists). A device polls it while a chat is open and reloads when it moves; see
  `docs/chat-live-updates.md`.
  `DELETE /v1/conversations/{conversation_id}` deletes a chat and, in one transaction, everything that belongs
  to it — messages, runs, run events and approvals — answering 204, 404 for an unknown id, and 409 while the
  chat has a queued or running run (the client stops it first). That check and the deletes share one write
  transaction, so a send accepted meanwhile either refuses the delete or finds no chat. Activity and Feed rows
  are read from runs, so a deleted scheduled chat leaves them too; stream readers of its runs are woken and
  end. After the commit the chat's attachment files are unlinked, and so are the card and Feed media
  files only this chat referenced. That is the file boundary: run artifact files under
  `runs/<run_id>/downloads` and `runs/<run_id>/outputs` keep their own lifecycle (only the publication
  record goes with the run; see [run artifacts](run-artifacts.md)), and copies a device already
  exported — share staging, a Photos save, a Finder copy — stay where they were put.
  **Revising a turn:** `POST /v1/conversations/{conversation_id}/messages/{message_id}/edit` takes a new `text`
  for one of the owner's messages, and `POST .../messages/{message_id}/regenerate` (no body) asks the same turn
  again, named by the owner's message or by its reply. Either cuts the chat back to that turn: every later
  message is deleted, the cut runs stay in `runs` and in Activity, and one fresh run answers the kept turn from
  the stored history. Providers get the whole history on every run and keep no session, so the cut is the whole
  of the provider-side reset. Both answer 201 with the run, 404 for an unknown chat or message, 422 when the
  named message is not a turn that route can cut (a reply cannot be edited, a reply with no owner turn above it
  cannot be re-asked), 409 while the chat has a queued or running run (the client stops it first), and 503 while
  the engine is stopping. The cut, the new run and the message's new `run_id` commit in one write transaction. A
  revision is not replayed automatically: an ambiguous failure is left to the chat's next load. The routes are
  listed as the `message_edit` feature of `GET /v1/version`, and an app reaches them only when it is listed.
