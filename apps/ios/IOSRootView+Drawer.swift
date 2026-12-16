import MaxKit
import SwiftUI

/// The root view's drawer: the scrim, the panel, and what its rows and
/// footer do. The drawer reads the connection, so while the Mac is out of
/// reach it says so and keeps search and compose waiting.
extension IOSRootView {

    /// The dim over the live screen, deepening with the edge pan.
    var drawerScrim: some View {
        DrawerScrim(onClose: closeDrawer, progress: drawerProgress)
    }

    private var drawerProgress: CGFloat {
        let width = DrawerLayout.drawerWidth(containerWidth: containerWidth)
        guard width > 0 else { return isDrawerPresented ? 1 : 0 }
        return mainScreenOffset / width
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
            needsYouCount: needsYou?.count ?? 0,
            searchText: $drawerSearchText,
            onSelect: select,
            onSearch: { text in sideChatList?.setQuery(text) },
            onOpenSideChat: openSideChat,
            onRenameSideChat: renameSideChat,
            onPinSideChat: pinSideChatAction,
            onDeleteSideChat: deleteSideChat,
            onSettings: { openSettingsFromDrawer() },
            onNewChat: { openNewChatFromDrawer() },
            onNeedsYou: openNeedsYou,
            focusesTitle: isDrawerPresented // not while only being dragged out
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
        .offset(x: drawerDragOffset.map { $0 - width } ?? 0)
        .transition(.move(edge: .leading))
    }

    /// The edge pan (task 927): from the left edge it opens the drawer
    /// and follows the finger; left on the strip beside the open drawer
    /// it closes it. A rejected token's screen has no drawer button,
    /// so it has no edge pan either.
    var drawerEdgePan: HorizontalPan {
        HorizontalPan(
            begins: { pan in
                !connection.isTokenRejected && DrawerSwipe.beginsEdgePan(
                    isOpen: isDrawerPresented, drawerWidth: drawerWidth, pan: pan)
            },
            onChange: { pan in
                // Reduce Motion: no follow; the release snaps.
                guard !reduceMotion else { return }
                if drawerDragOffset == nil, !isDrawerPresented {
                    KeyboardDismissal.resignFirstResponder()
                }
                drawerDragOffset = DrawerSwipe.edgePanOffset(
                    isOpen: isDrawerPresented, drawerWidth: drawerWidth,
                    translationWidth: pan.translation.width)
            },
            onEnd: settleDrawerPan
        )
    }

    private var drawerWidth: CGFloat {
        DrawerLayout.drawerWidth(containerWidth: containerWidth)
    }

    /// The finger lifted, or UIKit cancelled the pan (nil: rest).
    private func settleDrawerPan(_ end: HorizontalPanUpdate?) {
        guard let end else { return settleDrawer(open: isDrawerPresented) }
        let offset = DrawerSwipe.edgePanOffset(
            isOpen: isDrawerPresented, drawerWidth: drawerWidth,
            translationWidth: end.translation.width)
        settleDrawer(open: DrawerSwipe.settlesOpen(
            isOpen: isDrawerPresented, offset: offset,
            velocityWidth: end.velocity.width, drawerWidth: drawerWidth))
    }

    /// Rests the drawer open or shut: the drag offset animates first
    /// and `isDrawerPresented` flips once it lands. Reduce Motion snaps.
    private func settleDrawer(open: Bool) {
        guard !reduceMotion else {
            drawerDragOffset = nil
            if open, !isDrawerPresented {
                openDrawer()
            } else if !open, isDrawerPresented {
                closeDrawer()
            }
            return
        }
        withAnimation(.snappy(duration: 0.28), completionCriteria: .logicallyComplete) {
            drawerDragOffset = open ? drawerWidth : 0
        } completion: {
            // A tap meanwhile cleared the drag and decided the rest; keep it.
            guard drawerDragOffset == (open ? drawerWidth : 0) else { return }
            drawerDragOffset = nil
            if open, !isDrawerPresented {
                openDrawer()
            } else if !open, isDrawerPresented {
                closeDrawer()
            }
        }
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

    /// The pin action the rows offer, or nil while the engine cannot pin.
    /// Kept out of the `DrawerView` call so the type checker resolves the
    /// optional closure on its own.
    private var pinSideChatAction: ((DrawerSideChat) -> Void)? {
        guard sideChatList?.canPin == true else { return nil }
        return { chat in pinSideChat(chat) }
    }

    private func pinSideChat(_ chat: DrawerSideChat) {
        Task { await sideChatList?.togglePin(chat) }
    }

    /// Deletes one side chat; when it was somehow the open one, the
    /// session opens the newest remaining chat or a new one. The session
    /// knows the delete is this device's own before it starts, so a 404
    /// for the chat meanwhile never says another device deleted it.
    private func deleteSideChat(id: String) {
        chatSession?.deletionStarted(id: id)
        Task {
            guard let outcome = await sideChatList?.delete(id: id) else {
                chatSession?.deletionFailed(id: id)
                return
            }
            // The session decides what the outcome leaves: see
            // `deletionEnded(id:outcome:)`.
            await chatSession?.deletionEnded(id: id, outcome: outcome)
        }
    }

    private func openSettingsFromDrawer() {
        closeDrawer()
        isSettingsPresented = true
    }

    /// Opens the drawer and loads its side chats for the chat that is open now.
    func openDrawer() {
        // The composer is covered by the drawer in this same update, and a field
        // hidden in that update kept the keyboard up over the drawer. Resign it
        // here, before the drawer covers it (task 301).
        KeyboardDismissal.resignFirstResponder()
        drawerDragOffset = nil
        isDrawerPresented = true
        Task {
            await loadDrawerChats()
            if let client = connection.client { await refreshNeedsYou(client: client) }
        }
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
        drawerDragOffset = nil
        isDrawerPresented = false
    }
}

/// A black dim over the live screen while the drawer is open, light in light mode and strong in
/// dark mode, so the pushed-aside screen reads as inactive in both. The screen stays visible at
/// the right edge and never turns into a grey blur. It is the accessible "Close the menu" button.
///
/// A tap anywhere closes the drawer, but the accessibility element covers only the visible strip
/// beside the drawer: with a whole-screen frame, an automated tap on its label landed on a drawer
/// row under it (task 301).
struct DrawerScrim: View {
    let onClose: () -> Void
    /// How far out the drawer is, 0 shut to 1 open (task 927).
    var progress: CGFloat = 1
    @Environment(\.colorScheme) private var colorScheme
    /// The strip the drawer leaves in view, measured from this view's width.
    @State private var stripWidth: CGFloat = 0

    private var dim: Double {
        DrawerLayout.scrimOpacity(for: colorScheme) * Double(min(max(progress, 0), 1))
    }

    var body: some View {
        Color.black
            .opacity(dim)
            .ignoresSafeArea()
            .contentShape(Rectangle())
            .onTapGesture(perform: onClose)
            .overlay(alignment: .trailing) { closeTarget }
            .onGeometryChange(
                for: CGFloat.self,
                of: { DrawerLayout.visibleStripWidth(containerWidth: $0.size.width) }
            ) { width in
                stripWidth = width
            }
            .transition(.opacity)
    }

    /// The "Close the menu" element, over the visible strip only.
    private var closeTarget: some View {
        Color.clear
            .frame(width: stripWidth)
            .contentShape(Rectangle())
            .onTapGesture(perform: onClose)
            .accessibilityElement()
            .accessibilityLabel("Close the menu")
            .accessibilityIdentifier("drawer-close")
            .accessibilityAddTraits(.isButton)
            .accessibilityAction { onClose() }
    }
}
