# Max architecture: engine and API: store

Part of [Max architecture: engine and API](../engine-api.md).

## Engine (maxd)

- **Store:** one SQLite file (conversations, messages, run events, activity, approvals, goals, schedules, devices).
  Migrations keyed by `PRAGMA user_version`. No ORM. A chat or scheduled run records `prompt_version`, the
  opaque `PROMPT_VERSION` id of the template set it was built with, when its provider call starts. The id is a
  hash-derived integer over the templates on fixed inputs, not ordered and not every byte sent (tool schemas
  are covered by the prompt-surface snapshot, which records the id); memory tidy and ideas runs use their own
  prompts and record none. Runs recorded before the id was hash-derived keep the old counters 1..17,
  which the id never equals. A store whose `user_version` is newer than
  this maxd knows is refused untouched at startup, so a rollback never runs on an unknown schema.
