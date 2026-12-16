# Max architecture: agent and approvals: history across turns

Part of [Max architecture: agent and approvals](../agent.md).

- **History across turns (task 338):** Max stays stateless — no CLI session — so a run's tool
  calls and short results are stored as a digest with its assistant message (migration 27) and
  travel inside that turn in later histories, under a `[Tool record from that turn]` header the
  prompt names as data, not instructions. The digest is engine-internal: the API never sends it,
  and private runs (memory tidy, text jobs) never store one, because their tool results can hold
  memory text or private input. History has a budget (24,000 characters, digests and summary
  included): past it, older turns fold extractively — one short line each, tool record kept —
  into a summary stored on the conversation with the last folded message as its watermark.
  Reserve the current question and its steered corrections, then as many of the newest twelve
  turns as fit verbatim. If the current input alone exceeds the budget, it still travels whole.
  The summary shown to the provider uses only the space left: whole lines, with tool records and
  attachment stubs preferred. It does not shorten the stored summary. A prior watermark that
  covers a reserved turn is ignored; any needed summary is rebuilt from the earlier turns,
  without rewriting messages or files (task 784). Folding is a pure function, no provider call.
  The summary carries no taint yet: that arrives with task 319, and until then a summary is only
  as trusted as the turns it folded, which the prompt rule above covers.
