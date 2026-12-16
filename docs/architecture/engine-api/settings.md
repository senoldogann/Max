# Max architecture: engine and API: settings

Part of [Max architecture: engine and API](../engine-api.md).

## Operations

- **Settings:** each setting comes from its `MAX_*` environment variable, then `<data_dir>/settings.json`
  (version 1, strict schema), then the default; an empty environment variable or file value counts as unset.
  The file holds only `provider`, `opencode_go_model`, `claude_model`, `claude_effort`, `public_url`, `tailnet_port` and the three APNs ids; it
  never holds `data_dir`, `log_dir`, `host`, `port`, a key or a token, which stay in the environment or the
  Keychain. Only maxd writes it: `GET /v1/settings` returns the values, their source and `file_problem` (null
  when the file is fine; otherwise `path`, `setting` and `reason`, never a value; the name is `setting`, not
  `key`, because the log formatter redacts a field called `key`), and `PUT /v1/settings` on the Mac listener
  validates with the same schema, merges the keys in the body, writes atomically with mode 0600 and stops the
  engine so launchd starts it again with the new values; a dev `uv run maxd` only stops. While a run is active
  the PUT is refused with 409 unless the body sets `restart_now`, and once the file is saved the engine takes
  no new chat message (503, as during any shutdown) until it has restarted. A file that cannot be
  read (OS error or invalid UTF-8), parsed or validated is logged at error with its path and
  `error_type`, reported as `file_problem` and ignored, so maxd starts with the values it can trust;
  maxd never rewrites the file on its own, and a later PUT repairs it.
