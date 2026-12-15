# Max architecture: apps: pairing

Part of [Max architecture: apps](../apps.md).

## Apps

- **Pairing:** the Mac app shows a QR code with the tailnet URL and a one-time code; the phone exchanges it for a
  pending device token in the Keychain. Only the Mac's authenticated reply completes or refuses pairing. The phone
  checks again after it wakes; its polling budget pauses the wait without deleting the pending credential. **Check
  again** resumes the wait. **Start over** forgets this attempt locally; a pending row can remain on the Mac until it
  expires, or the owner can remove it in Devices. An interrupted exchange can likewise leave a pending row.
  **Unpair this iPhone** forgets only the captured pairing, after the Mac confirms removal or rejects that exact
  credential on a retry after a lost response. An ambiguous failure keeps the credentials for another attempt.
- **Tailnet exposure:** maxd binds two loopback sockets: the Mac app uses 8770; only `MAX_TAILNET_PORT`
  (default 8771) is for `tailscale serve`. The second listener does not mount pairing administration or
  either local MCP endpoint. It alone reads proxy identity headers, which do not grant authorization.
  `MAX_PUBLIC_URL` supplies the advertised pairing URL when configured. MagicDNS and HTTPS certificates
  are needed and the tailnet name appears in public certificate logs. Ports 443 and 10000 belong to
  another app and are never touched; Funnel stays off.
- **Tailnet access step.** The Mac reads its own tailnet name and forwards the port maxd listens on
  (`MAX_TAILNET_PORT`, 8771 by default) with `tailscale serve`, so a paired iPhone reaches Max at
  `https://<mac>.<tailnet>.ts.net:<port>`. The step is in the welcome window and in Settings → Engine;
  both write `public_url` and `tailnet_port` through `PUT /v1/settings`, and the engine stops and
  starts again with the values, which the pane waits out.
  - **Detection is the CLI, not a setting.** The app runs `tailscale status --json` from the app's own
    copy at `/Applications/Tailscale.app/Contents/MacOS/Tailscale`, else `tailscale` on `PATH` (the
    App Store build ships no CLI there). `Self.DNSName` gives the tailnet name and `BackendState`
    says whether the tunnel is up. A state other than `Running`, or no CLI at all, means Tailscale is
    off or not installed: the pairing sheet says so, and Max never falls back to a public address, a
    tunnel of its own, or port 443.
  - **The forward is one command:** `tailscale serve --bg --https=<port> http://127.0.0.1:<tailnet port>`.
    `--bg` keeps the rule after the command ends, `tailscale serve status` reads it back, and
    `tailscale serve reset` removes it. The port in the address the owner reads is the same port the
    forward names and the same port maxd binds, so the three are never edited apart.
  - 443 and 10000 belong to another app, so neither is served nor bound. 8770 is the Mac app's own
    loopback listener and is never a serve port. Funnel stays off, so the service is reachable on the
    tailnet only.
