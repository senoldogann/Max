#if DEBUG
import SwiftUI
import MaxKit

/// The sample Library screen in light and dark, plus the profile without a connection.

#Preview("Library, light") {
    NavigationStack {
        LibraryScreen()
            .mainScreenChrome(
                avatarState: .sleeping,
                contextIcon: .more,
                contextLabel: "Open the profile",
                onMenu: {},
                onContext: {}
            )
    }
}

#Preview("Library, dark") {
    NavigationStack {
        LibraryScreen()
            .mainScreenChrome(
                avatarState: .sleeping,
                contextIcon: .more,
                contextLabel: "Open the profile",
                onMenu: {},
                onContext: {}
            )
    }
    .preferredColorScheme(.dark)
}

#Preview("Drawer, light") {
    drawerPreview
}

#Preview("Drawer, dark") {
    drawerPreview
        .preferredColorScheme(.dark)
}

private var drawerPreview: some View {
    DrawerViewPreview()
}

private struct DrawerViewPreview: View {
    @State private var searchText = ""

    var body: some View {
        DrawerView(
            tabs: Destination.allCases.map(\.drawerTab),
            selectedID: Destination.chat.rawValue,
            sideChats: [
                DrawerSideChat(
                    id: "1",
                    title: "Invoice reconciliation",
                    preview: "The three March invoices add up to 4,120 TL.",
                    activityAt: .now
                ),
                DrawerSideChat(id: "2", title: "New chat", preview: nil, activityAt: nil),
            ],
            sideChatsFailure: nil,
            searchText: $searchText,
            onSelect: { _ in },
            onSearch: { _ in },
            onOpenSideChat: { _ in },
            onRenameSideChat: { _, _ in },
            onSettings: {},
            onNewChat: {}
        )
    }
}

#Preview("Profile, light") {
    ProfileSheet(
        avatarState: .sleeping,
        connection: .unavailable("Pair this iPhone with Max on your Mac."),
        chatSession: nil,
        initialSegment: .activity,
        onOpenConversation: { _ in }
    )
}

#Preview("Profile, dark") {
    ProfileSheet(
        avatarState: .sleeping,
        connection: .unavailable("Pair this iPhone with Max on your Mac."),
        chatSession: nil,
        initialSegment: .activity,
        onOpenConversation: { _ in }
    )
        .preferredColorScheme(.dark)
}

#Preview("Settings, light") {
    SettingsSheet(
        connection: .unavailable("Pair this iPhone with Max on your Mac."),
        onUnpaired: {}
    )
}

#Preview("Settings, dark") {
    SettingsSheet(
        connection: .unavailable("Pair this iPhone with Max on your Mac."),
        onUnpaired: {}
    )
        .preferredColorScheme(.dark)
}
#endif
