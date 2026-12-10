#if DEBUG
import SwiftUI
import MaxKit

/// The sample iOS screens in light and dark, plus the profile without a connection.

#Preview("Feed, light") {
    NavigationStack {
        FeedScreen(title: "Feed", sections: SampleData.feedSections)
            .mainScreenChrome(
                avatarState: .sleeping,
                contextIcon: .more,
                contextLabel: "Open the profile",
                onMenu: {},
                onContext: {}
            )
    }
}

#Preview("Feed, dark") {
    NavigationStack {
        FeedScreen(title: "Feed", sections: SampleData.feedSections)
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

#Preview("Ideas, light") {
    NavigationStack {
        FeedScreen(title: "Ideas", sections: SampleData.ideaSections)
            .mainScreenChrome(
                avatarState: .sleeping,
                contextIcon: .more,
                contextLabel: "Open the profile",
                onMenu: {},
                onContext: {}
            )
    }
}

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
    DrawerView(
        tabs: IOSRootView.Destination.allCases.map(\.drawerTab),
        selectedID: IOSRootView.Destination.chat.rawValue,
        onSelect: { _ in },
        onSettings: {},
        onNewChat: {}
    )
}

#Preview("Profile, light") {
    ProfileSheet(
        avatarState: .sleeping,
        connection: .unavailable("Pair this iPhone with Max on your Mac.")
    )
}

#Preview("Profile, dark") {
    ProfileSheet(
        avatarState: .sleeping,
        connection: .unavailable("Pair this iPhone with Max on your Mac.")
    )
        .preferredColorScheme(.dark)
}

#Preview("Settings, light") {
    SettingsSheet(connection: .unavailable("Pair this iPhone with Max on your Mac."))
}

#Preview("Settings, dark") {
    SettingsSheet(connection: .unavailable("Pair this iPhone with Max on your Mac."))
        .preferredColorScheme(.dark)
}
#endif
