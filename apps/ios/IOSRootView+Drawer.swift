import MaxKit
import SwiftUI

/// The root view's drawer: the scrim, the panel, and what its rows and
/// footer do. The drawer reads the connection, so while the Mac is out of
/// reach it says so and keeps search and compose waiting.
extension IOSRootView {

    /// A light dim over the live screen. The drawer slides over the screen, so the screen
    /// stays visible at the right edge and never turns into a grey blur.
    var drawerScrim: some View {
        Color.black
            .opacity(MaxTheme.Shadow.scrimOpacity)
            .ignoresSafeArea()
            .contentShape(Rectangle())
            .onTapGesture(perform: closeDrawer)
            .accessibilityLabel("Close the menu")
            .transition(.opacity)
    }

    func drawer(width: CGFloat) -> some View {
        DrawerView(
            tabs: Destination.allCases.map(\.drawerTab),
            selectedID: selection.rawValue,
            sideChats: sideChatList?.rows ?? [],
            sideChatsFailure: sideChatList?.failure,
            chatsAvailability: connection.isConnected ? .available : .unreachable,
            searchText: $drawerSearchText,
            onSelect: select,
            onSearch: { text in sideChatList?.setQuery(text) },
            onOpenSideChat: openSideChat,
            onRenameSideChat: renameSideChat,
            onDeleteSideChat: deleteSideChat,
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

    /// Deletes one side chat; when it was somehow the open one, the
    /// session opens the newest remaining chat or a new one.
    private func deleteSideChat(id: String) {
        Task {
            if await sideChatList?.delete(id: id) == true {
                await chatSession?.conversationWasDeleted(id: id)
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
        Task {
            await sideChatList?.load(
                openConversationID: chatSession?.openConversationID, query: drawerSearchText
            )
        }
    }

    func closeDrawer() {
        isDrawerPresented = false
    }
}
