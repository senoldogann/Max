# Max architecture

Max is a personal assistant for one owner. The Mac runs everything; the iPhone is a remote over the owner's
tailnet. Speed of computer use and browser use comes first, then simplicity. This document is the contract every
PR follows; change it only in a PR that says why. Anything not built yet is marked **planned** where it is
described; everything else describes what the code does today.

The contract is the set of these files; this index only links them:

- [Engine and API](architecture/engine-api.md): shape, the API, problem reports, the store,
  operations, repository layout, porting from Dot, engineering rules and build order.
- [Guarded routes](architecture/guarded-routes.md): how a new route merges at the same API version.
- [Browser](architecture/browser.md)
- [Chrome history import](architecture/chrome-history.md): the separate, non-secret history
  design beside the vault (planned).
- [Desktop](architecture/desktop.md)
- [Live view](architecture/live.md)
- [Agent and approvals](architecture/agent.md): runs and the loop, the approval gate, notifications.
- [Providers](architecture/providers.md)
- [Schedules and ideas](architecture/schedules.md): goals and schedules, Feed and ideas.
- [Travel](architecture/travel.md): flight search quotes from Kiwi.com, shown as cards.
- [Memory](architecture/memory.md)
- [Hands](architecture/hands.md): shell, files and app launch behind the gate (planned).
- [Skills and MCP servers](architecture/skills.md): installing and running skills and MCP servers behind the gate (planned).
- [Apps](architecture/apps.md): Mac packaging and permissions, the iOS and Mac apps.
- [Calendar and reminders](architecture/calendar.md): the Mac's own Calendar and Reminders through
  EventKit, read and add, and how a write is approved.
- [Voice](architecture/voice.md): a spoken call on the iPhone and the Mac, live and on-device lanes (planned).
- [Device connectors](architecture/device-connectors.md): Calendar, Contacts, Reminders, Health, Home, Bluetooth and Apple Music on the owner's devices (planned).
