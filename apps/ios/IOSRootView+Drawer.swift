import MaxKit
import SwiftUI

/// The root view's drawer: the scrim, the panel, and what its rows and
/// footer do. The drawer reads the connection, so while the Mac is out of
/// reach it says so and keeps search and compose waiting.
extension IOSRootView {

    /// The dim over the live screen, which also closes the drawer on a tap.
    var drawerScrim: some View {
        DrawerScrim(onClose: closeDrawer)
    }

    func drawer(width: CGFloat) -> some View {
        DrawerView(
            tabs: Destination.allCases.map(\.drawerTab),
            selectedID: selection.rawValue,
            // Rows kept from before a connection loss stay hidden while the
            // Mac is out of reach: the drawer shows its caption and any
            // failure line instead of a list it cannot act on.
            sideChats: connection.isConnected ? sideChatList?.rows ?? [] : [],
            sideChatsFailure: sideChatList?.failure,
            chatsAvailability: connection.isConnected ? .available : .unreachable,
            searchText: $drawerSearchText,
            onSelect: select,
            onSearch: { text in sideChatList?.setQuery(text) },
            onOpenSideChat: openSideChat,
            onRenameSideChat: renameSideChat,
            onDeleteSideChat: deleteSideChat,
            onPinSideChat: pinSideChat,
            onSettings: { openSettingsFromDrawer() },
            onNewChat: { openNewChatFromDrawer() }
        )
        .frame(width: width, alignment: .leading)
        .frame(maxHeight: .infinity, alignment: .top)
        .background {
            // The shadow hugs the panel's own shape. On the container it would draw a glow
            // around every label and icon.
            MaxTheme.ColorToken.background.color
                .ignoresSafeArea()
                .shadow(
                    color: .black.opacity(MaxTheme.Shadow.drawerOpacity),
                    radius: MaxTheme.Shadow.drawerRadius,
                    x: MaxTheme.Shadow.drawerX
                )
        }
        .transition(.move(edge: .leading))
    }

    private func select(_ id: String) {
        guard let destination = Destination(rawValue: id) else { return }
        selection = destination
        closeDrawer()
    }

    private func openNewChatFromDrawer() {
        selection = .chat
        closeDrawer()
        chatSession?.startNewConversation()
    }

    /// Opens one side chat in the Chat tab and closes the drawer.
    private func openSideChat(_ id: String) {
        selection = .chat
        closeDrawer()
        Task { await chatSession?.open(conversationID: id) }
    }

    private func renameSideChat(id: String, title: String) {
        Task { await sideChatList?.rename(id: id, title: title) }
    }

    /// Pins or unpins one side chat; the list reloads so the row moves at once.
    private func pinSideChat(id: String, pinned: Bool) {
        Task { await sideChatList?.setPinned(id: id, pinned: pinned) }
    }

    /// Deletes one side chat; when it was somehow the open one, the
    /// session opens the newest remaining chat or a new one. The session
    /// knows the delete is this device's own before it starts, so a 404
    /// for the chat meanwhile never says another device deleted it.
    private func deleteSideChat(id: String) {
        chatSession?.deletionStarted(id: id)
        Task {
            if await sideChatList?.delete(id: id) == true {
                await chatSession?.conversationWasDeleted(id: id)
            } else {
                chatSession?.deletionFailed(id: id)
            }
        }
    }

    private func openSettingsFromDrawer() {
        closeDrawer()
        isSettingsPresented = true
    }

    /// Opens the drawer and loads its side chats for the chat that is open now.
    func openDrawer() {
        isDrawerPresented = true
        Task { await loadDrawerChats() }
    }

    /// Loads the side chats into the list the app holds now. One load path for
    /// the drawer opening and for a reconnect under an open drawer.
    func loadDrawerChats() async {
        // Without a connection the load can only fail, and its error line
        // would sit under the unreachable caption for no reason.
        guard connection.isConnected else { return }
        await sideChatList?.load(
            openConversationID: chatSession?.openConversationID, query: drawerSearchText
        )
    }

    /// A reconnect builds a fresh side chat list, so an open drawer would show
    /// the empty caption until it was closed and opened again. Reload it here.
    func reloadDrawerIfOpen() async {
        guard isDrawerPresented else { return }
        await loadDrawerChats()
    }

    func closeDrawer() {
        isDrawerPresented = false
    }
}

/// A black dim over the live screen while the drawer is open, light in light mode and strong in
/// dark mode, so the pushed-aside screen reads as inactive in both. The screen stays visible at
/// the right edge and never turns into a grey blur. It is the accessible "Close the menu" button.
struct DrawerScrim: View {
    let onClose: () -> Void
    @Environment(\.colorScheme) private var colorScheme

    private var dim: Double {
        DrawerLayout.scrimOpacity(for: colorScheme)
    }

    var body: some View {
        Color.black
            .opacity(dim)
            .ignoresSafeArea()
            .contentShape(Rectangle())
            .onTapGesture(perform: onClose)
            .accessibilityElement()
            .accessibilityLabel("Close the menu")
            .accessibilityAddTraits(.isButton)
            .accessibilityAction { onClose() }
            .transition(.opacity)
    }
}
