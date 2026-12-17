#if DEBUG
import SwiftUI
import MaxKit

/// The drawer, the profile without a connection, and settings, in light and dark.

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
            chatsAvailability: .available,
            needsYouCount: 2,
            searchText: $searchText,
            onSelect: { _ in },
            onSearch: { _ in },
            onOpenSideChat: { _ in },
            onRenameSideChat: { _, _ in },
            onPinSideChat: nil,
            onDeleteSideChat: { _ in },
            onSettings: {},
            onNewChat: {},
            onNeedsYou: {}
        )
    }
}

#Preview("Profile, light") {
    ProfileSheet(
        connection: .unavailable("Pair this iPhone with Max on your Mac.", nil),
        chatSession: nil,
        segment: .constant(.activity),
        onOpenConversation: { _, _ in },
        unavailableButton: nil,
        onVisibleSegment: { _ in }
    )
}

#Preview("Profile, dark") {
    ProfileSheet(
        connection: .unavailable("Pair this iPhone with Max on your Mac.", nil),
        chatSession: nil,
        segment: .constant(.activity),
        onOpenConversation: { _, _ in },
        unavailableButton: nil,
        onVisibleSegment: { _ in }
    )
        .preferredColorScheme(.dark)
}

#Preview("Settings, light") {
    SettingsSheet(
        connection: .unavailable("Pair this iPhone with Max on your Mac.", nil),
        onUnpaired: {},
        unavailableButton: nil,
        reportCenter: IOSReportCenter(defaults: .standard),
        onReportProblem: {}
    )
}

#Preview("Settings, dark") {
    SettingsSheet(
        connection: .unavailable("Pair this iPhone with Max on your Mac.", nil),
        onUnpaired: {},
        unavailableButton: nil,
        reportCenter: IOSReportCenter(defaults: .standard),
        onReportProblem: {}
    )
        .preferredColorScheme(.dark)
}
#endif
