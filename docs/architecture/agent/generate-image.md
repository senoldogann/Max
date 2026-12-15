# Max architecture: agent and approvals: `generate_image`

Part of [Max architecture: agent and approvals](../agent.md).

- **`generate_image` (task 331):** drawn mode only. The model writes SVG or an HTML page that draws on a
  canvas; Max renders it to PNG in a headless browser started for that one drawing (the engine's own
  Playwright channel, a fresh temporary profile, never Max's): the context is offline and aborts every
  request, a content-security policy is the document's first element, the page is `about:blank` (no `file:`
  reads), and WebRTC cannot connect directly. An SVG is shown as a `data:` image, which runs no script. The
  PNG (at most 2048 px a side and 5 MB, five per reply) is stored as an attachment row naming the run that
  drew it (the task 331 migration), and the run's reply claims it in the transaction that writes the reply, so it
  arrives in the message's `attachments` like an upload; a run with no reply leaves it to the unclaimed
  sweep, and a device can never claim a drawn row. The model sees the picture in the tool result. Photo
  mode needs a paid image API and is not built. The apps show a reply's attachments in its bubble and open an
  image in the full-screen viewer (task 574).
