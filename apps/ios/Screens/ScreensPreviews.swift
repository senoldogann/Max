#if DEBUG
import SwiftUI
import MaxKit

/// The sample iOS screens in light and dark, plus the profile without a connection.

#Preview("Feed, light") {
    FeedScreen(title: "Feed", sections: SampleData.feedSections, avatarState: .sleeping, onMenu: {}, onContext: {})
}

#Preview("Feed, dark") {
    FeedScreen(title: "Feed", sections: SampleData.feedSections, avatarState: .sleeping, onMenu: {}, onContext: {})
        .preferredColorScheme(.dark)
}

#Preview("Ideas, light") {
    FeedScreen(title: "Ideas", sections: SampleData.ideaSections, avatarState: .sleeping, onMenu: {}, onContext: {})
}

#Preview("Library, light") {
    LibraryScreen(avatarState: .sleeping, onMenu: {}, onContext: {})
}

#Preview("Library, dark") {
    LibraryScreen(avatarState: .sleeping, onMenu: {}, onContext: {})
        .preferredColorScheme(.dark)
}

#Preview("Drawer, light") {
    DrawerView(onClose: {}, onSettings: {}, onNewChat: {})
}

#Preview("Drawer, dark") {
    DrawerView(onClose: {}, onSettings: {}, onNewChat: {})
        .preferredColorScheme(.dark)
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
    SettingsSheet()
}

#Preview("Settings, dark") {
    SettingsSheet()
        .preferredColorScheme(.dark)
}
#endif
