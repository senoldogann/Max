# Max architecture: agent and approvals: owner steering

Part of [Max architecture: agent and approvals](../agent.md).

- **Owner steering (task 340):** a message the owner sends while a chat run is working is stored
  at once with its own queued run, as before, and delivered to the running run at its next MCP
  tool boundary: after the tool result is built, one atomic store claim takes every queued owner
  message in the same conversation — only while that run is still running and is an interactive
  chat run (no schedule), so parallel tool calls race and exactly one result carries the notes,
  and the memory tidy endpoint, which has no steering store, never steers. The model sees one
  extra text block after the tool result (result text and error flag untouched), each message in
  order inside an `<owner_message>` fence under a line saying the owner sent it while the run was
  working and it steers the current reply; the base prompt says owner messages can arrive this
  way. A steered run ends `done` with `chat_started` set, a terminal `Done` event and
  `runs.steered_into` naming the run that received it, so its watchers see started then done; it
  gets no activity row, and the transcript keeps the owner message where it was sent, before the
  reply that answers it. `steered_into` rides additively on the message and created-run responses
  (API 3). If the run ends or stops before any boundary, nothing is claimed and the queued run
  starts next, as it did before steering. A queued skill run (task 236) is never steered: the claim
  takes only the queued messages before the first one, and the rest start as their own turns. The
  same holds for the first queued message carrying a file (task 723): the note carries text only,
  so that message and every one behind it stay queued and the file reaches its own run.
