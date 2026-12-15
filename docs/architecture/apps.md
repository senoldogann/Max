# Max architecture: apps

One file per area; a feature changes only its own file.

## Parts

- [Packaging](apps/packaging.md): one app, open at login, MaxAgent.
- [Engine install](apps/engine-install.md): Python outside the bundle, install, update and restore.
- [Grants](apps/grants.md): privacy grants and the development loop.
- [iOS app](apps/ios.md): the iPhone app.
- [Menu bar](apps/menu-bar.md): menu bar status and notices.
- [Mac app](apps/mac-app.md): the Mac app and its launch at login.
- [Revising a message](apps/revising.md): edit and ask again.
- [Noticing a lost engine](apps/lost-engine.md): the lost-engine check in an open chat.
- [Writing while unreachable](apps/offline-composer.md): the composer while Max is unreachable.
- [Notification reply](apps/notification-reply.md): answering a finished run from its notification.
- [Latest chat wins](apps/latest-chat.md): chat selection order.
- [Pairing](apps/pairing.md): pairing and tailnet exposure.
- [Background updates](apps/background-updates.md): keeping the phone current while the app is closed (draft).

## Apps

- `MaxKit` Swift package: API client (REST, SSE, WebSocket), hand-written models (see the [API bullet](engine-api/api.md)), design tokens and components from
  `docs/design.md`, Lucide icon assets.
