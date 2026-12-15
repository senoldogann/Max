# Max architecture: apps: Mac app

Part of [Max architecture: apps](../apps.md).

## Apps

- **Mac app:** `NavigationSplitView` + inspector, menu bar item with status and kill switch, onboarding for the
  background agent, grants, the dictation model and the iPhone access step that writes the tailnet address and
  port; pairing from a sheet in Devices. There is no cookie import in the
  app (see the Browser bullet). Dictation as on iOS.

### Mac app at login

A login-item launch leaves Max in the menu bar, with no restored app window. Launching Max
from the Dock, Finder or Spotlight opens its main window. The menu bar's **Open Max** command
also brings it forward. The engine startup and notification listeners do not require a window.
