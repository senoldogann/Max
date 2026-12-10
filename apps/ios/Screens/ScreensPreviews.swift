#if DEBUG
import SwiftUI
import MaxKit

/// Every iOS screen in light and dark. The screens read `SampleData` only.

#Preview("Goals, light") {
    GoalsScreen(avatarState: .sleeping, onMenu: {}, onContext: {})
}

#Preview("Goals, dark") {
    GoalsScreen(avatarState: .sleeping, onMenu: {}, onContext: {})
        .preferredColorScheme(.dark)
}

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
    ProfileSheet(avatarState: .sleeping)
}

#Preview("Profile, dark") {
    ProfileSheet(avatarState: .sleeping)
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
