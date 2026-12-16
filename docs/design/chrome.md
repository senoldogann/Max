# Max design language: main chrome

Part of [Max design language](../design.md).

## Screens and components

- **Main chrome:** top-left menu button, top-center avatar + name pill, top-right context button (more, filters, or
  an "Invite"-style capsule). The avatar sits fully below the status bar, the name pill sits under the elf's feet, and
  the content scrolls under the chrome: the chrome has no background of its own, and each screen softens its top
  edge with the platform soft scroll-edge effect, so rows fade instead of cutting off under it. The two circles are
  44 pt on the shared glass circle (`maxGlassCircle`, the tab bar and composer's glass; task 901), like the
  chat's jump-to-end circle on iPhone and Mac, and every touch target is at least 44 pt. The name pill is one
  glass shape with 16 pt
  corners (a capsule while it holds one line), "Max" in `namePill` and no status dot. While there is
  something to say, a second line in `caption` says it: what Max is doing in words from the closed action kinds
  ("youtube.com'da geziniyor"), "Onay gerekiyor" in `link` while a run waits on the owner, or "Bağlı değil" while the
  app has no live connection; when idle, nothing shows. The second line grows down over the content without moving
  the layout, and is capped at 240 pt with the middle truncated. Tapping the avatar opens its menu: "Soul and Memory" (the profile's Soul and
  Memory segment), "Background color" (the Appearance avatar background choices, checked on the current one) and
  "Open the profile"; the context circle opens the profile directly. Without a live connection the context circle
  hides and the avatar is not a button. Once the Mac rejects
  the iPhone's token, the whole screen is the avatar with "Bağlı değil" and the pair-again state: no tabs, menu or
  profile. On the Mac the line sits in the status pill over the chat (`docs/mac-design.md`).
