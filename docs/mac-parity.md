# iPhone to Mac parity

Task 578, on owner decision 3265: every iPhone feature ships on the Mac too.
This matrix is read from the code on `origin/main`, one row per
iPhone screen, sheet, card or gesture feature. The Mac counterpart is a file in
this repository, or `MISSING` when the Mac has nothing for it. Each gap is one
line; the lead turns each gap into a task.

`apps/scripts/check-mac-parity.py` checks this file: every required row is
present, every named Mac file exists, no row is left without a gap, and each
row's named counterpart still contains the symbol that row claims (for the
`MISSING` row, that no Mac library file has appeared).

## Matrix

| iPhone feature | Mac counterpart | design/macos.md | Gap |
| --- | --- | --- | --- |
| Chat screen (`apps/MaxKit/Sources/MaxKit/Chat/ChatScreen.swift`) | `apps/mac/MacRootView+Columns.swift` | Same `ChatScreen` in the detail column, centered in `readableColumn()` | None: chat and pages share the 720 pt column |
| Composer and attachments (`apps/MaxKit/Sources/MaxKit/Chat/Composer.swift`) | `apps/MaxKit/Sources/MaxKit/Chat/ChatScreen.swift` | Composer edges level with the bubbles in the same column | Attachments have no Mac-specific check; the picker is the shared one. A message's pictures are one shared view in the bubble on both platforms (task 623) |
| Approval card (`apps/MaxKit/Sources/MaxKit/Chat/ApprovalCard.swift`) | `apps/mac/ApprovalsInspector.swift` | Card in the chat, the same decisions in the inspector | None: both surfaces show the same card |
| Live card (`apps/MaxKit/Sources/MaxKit/Chat/LiveBrowserCard.swift`) | `apps/mac/MacInspector.swift`, `apps/mac/MacLiveViewerWindow.swift` | Live panel in the inspector; Expand (or a double click) opens the viewer window | The viewer window and its zoom are shared MaxKit code; the screen tour does not open the viewer window yet |
| Profile segments (`apps/ios/Screens/Profile/ProfileSegmentedBar.swift`) | `apps/mac/MacInspector.swift` | A capsule segment bar at the top of the inspector | iPhone has five segments; the Mac inspector has four (Activity, Approvals, Live view, Soul and Memory), and Schedules is a rail destination with a summary in the Activity segment |
| Soul and Memory (`apps/ios/Screens/Profile/SoulAndMemorySegment.swift`) | `apps/mac/MemoryInspector.swift` | Same cards, edit like SOUL | iPhone shows IDENTITY.md as the name and Edit capsule above the Soul and Memory card pair; the Mac stacks the Identity card above the same two cards |
| Feed (`apps/ios/Screens/Feed/FeedScreen.swift`) | `apps/mac/MacPageScreens.swift` | Page frame, day-grouped post rows (`apps/mac/MacFeedScreen.swift`), ellipsis Refresh | No feed prompt card: the engine stores no prompt and offers no generate yet |
| Ideas (`apps/ios/Screens/Ideas/IdeasScreen.swift`) | `apps/mac/MacPageScreens.swift` | Page frame, day-grouped rows (`apps/mac/MacIdeasScreen.swift`), New ideas pill in the title row, starter cards under the list | iPhone swipe actions become a context menu on the Mac |
| Goals (`apps/MaxKit/Sources/MaxKit/Goals/GoalsScreen.swift`) | `apps/mac/MacPageScreens.swift` | Shared screen in the Mac page frame (`apps/mac/MacPageFrame.swift`), 900 pt column | Editor sheet is not checked for Mac width |
| Schedules (`apps/MaxKit/Sources/MaxKit/Schedules/SchedulesScreen.swift`) | `apps/mac/MacPageScreens.swift` | Shared screen in the Mac page frame (`apps/mac/MacPageFrame.swift`), 900 pt column, create plus in the title row | No Schedules segment in the Mac inspector; it is a rail destination, with a summary in the Activity segment |
| Settings pages (`apps/ios/Screens/Settings/SettingsSheet.swift`) | `apps/mac/MacSettingsView.swift` | Settings scene, sidebar of sections, grouped forms | Dictation pane has no live preview check; Appearance preview exists |
| Pairing (`apps/ios/Screens/Pairing/PairingScreen.swift`) | `apps/mac/PairingPromptPanel.swift` | The Mac is the host | Mac has no scanner by design; the prompt panel covers the Mac half |
| Notifications and answers (`apps/ios/Push/PushRegistrar+Responses.swift`) | `apps/mac/ApprovalNotifier.swift` | Allow and deny from the notification | The Mac posts local notifications only; no remote push registration |
| Drawer (`apps/ios/Screens/Drawer/DrawerView.swift`) | `apps/mac/MacCommandPalette.swift` | Side chats as the command palette's recents (task 856), with rename, pin and delete on each row and "Show all chats" past the cap | No New chat row in the palette; the rail's New chat covers it |
| Search (`apps/ios/Screens/Drawer/DrawerView.swift`) | `apps/mac/MacCommandPalette.swift` | The `⌘K` command palette searches chats through the engine's `query` | Local matches (goals, schedules, settings, destinations) not built; the palette footer says chats only |
| Activity (`apps/MaxKit/Sources/MaxKit/Activity/ActivityScreen.swift`) | `apps/mac/MacPageScreens.swift`, `apps/mac/MacInspector.swift` | Page frame, timeline in the 900 pt column, ellipsis Refresh; the same runs in the inspector's Activity segment | Run sheet is not checked for Mac width; the tour captures the page and the segment |
| Voice (`apps/MaxKit/Sources/MaxKit/Voice/ReplySpeaker.swift`) | `apps/mac/MacSettingsView.swift` | Dictation locale row in Settings | Reply speech is shared; Mac dictation grant is in the Setup checklist |
| Library | MISSING | None yet | Library is not on the iPhone either; task 572 brings it, the Mac half follows in that PR |

## Mac-only surfaces

Three Mac surfaces have no iPhone row, because the Mac is the host: the menu bar
panel (`apps/mac/MaxMenuBar.swift`), the welcome window with the setup checklist
(`apps/mac/MacOnboardingView.swift`), and the problem report window
(`apps/mac/MacReportsPane.swift`). Decision 3265 does not ask for iPhone copies
of them.

## How to read a row

A row with `MISSING` means the Mac has no counterpart: that is a gap for the
lead, not a bug in this file. A row that names two files means the feature is
shared code from MaxKit, drawn by both apps, and only the Mac's frame is the
Mac's own. The gap column never says "none" when the artifacts have not been
compared; the first `mac-screen-tour` artifact is where that comparison starts.
