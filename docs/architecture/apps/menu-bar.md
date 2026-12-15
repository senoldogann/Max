# Max architecture: apps: menu bar

Part of [Max architecture: apps](../apps.md).

## Apps

- **Menu bar status and notices:** one app-owned poller (`apps/mac/MaxStatusPoller.swift`) reads
  `GET /v1/runs/active`, `GET /v1/approvals?status=pending` and `GET /v1/feed` together every five seconds for
  the life of the app, because scheduled work ends or waits with no window open. It is the only background
  polling loop: the approval notifier is handed each poll's pending list instead of polling itself. The menu bar
  item shows idle, working with a run count, or needs-you with the waiting approval count, and sets the Dock
  badge to that count. A newly finished, failed or interrupted scheduled run posts one local notification, titled
  by its prompt (or the app's "Scheduled work") and worded by the app's catalog; the feed rows from the first
  poll after launch are taken as already read, so a launch never replays yesterday's runs, and nothing is posted
  while Max's main window is key. Permission is asked on the first notification, never at launch.
