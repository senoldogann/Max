import MaxKit
import SwiftUI

/// The command palette's wiring in the root frame, split out of
/// `MacRootView.swift` so each file stays under the size rule. The state
/// lives in the root; the palette itself is `MacCommandPalette`.
extension MacRootView {

    /// Search from the rail or `⌘K`: the command palette over whichever
    /// destination shows, or away again when it is already open, so the
    /// shortcut toggles. Opening a chat from it switches to Chat.
    func toggleCommandPalette() {
        if isCommandPaletteShown {
            closeCommandPalette()
            return
        }
        if case .ready(_, _, _, _, let client) = connection {
            commandPaletteList = SideChatList(client: client)
        } else {
            commandPaletteList = nil
        }
        isCommandPaletteShown = true
    }

    func closeCommandPalette() {
        isCommandPaletteShown = false
        commandPaletteList = nil
    }

    /// The palette over its scrim, centered on the window
    /// (`docs/mac-design.md`, "Search"); a click on the scrim closes it.
    @ViewBuilder
    var commandPaletteOverlay: some View {
        if isCommandPaletteShown {
            ZStack {
                Color.black.opacity(MaxTheme.Shadow.modalScrimOpacity)
                    .ignoresSafeArea()
                    .onTapGesture { closeCommandPalette() }
                    .maxPointerCursor()
                    .accessibilityLabel(Text("Hide panel"))
                    .accessibilityIdentifier("command-palette-scrim")
                MacCommandPalette(
                    list: commandPaletteList,
                    onOpen: { id in
                        closeCommandPalette()
                        openSideChat(id)
                    },
                    onRename: renameSideChat,
                    onDelete: deleteSideChat,
                    onPin: pinSideChat,
                    onClose: closeCommandPalette
                )
                .padding(24)
            }
            .transition(.opacity)
        }
    }
}
