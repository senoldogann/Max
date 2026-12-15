# Max architecture: agent and approvals: `watch_video`

Part of [Max architecture: agent and approvals](../agent.md).

- **`watch_video` (task 331):** a video's captions as `[m:ss] text` lines, through the same public-only fetch,
  gate category (web browsing) and `web_content` fence as `web_fetch`. A YouTube address is read through the
  watch page's caption tracks (timedtext, asked for as WebVTT), preferring the asked language and a written
  track over an automatic one; any other address through its `<track kind="captions|subtitles">` files, or as
  a WebVTT file itself. A video with no captions answers that it has none: nothing is guessed from the title,
  and the video or its sound is never downloaded. Its result is untrusted text, so it is a taint source
  (`maxd.agent.taint.TOOL_TRUST`); a drawing from `generate_image` is the run's own and does not taint.
