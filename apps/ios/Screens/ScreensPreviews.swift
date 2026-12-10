#if DEBUG
import SwiftUI
import MaxKit

/// Every iOS screen in light and dark. The screens read `SampleData` only.

#Preview("Goals, light") {
    GoalsScreen()
}

#Preview("Goals, dark") {
    GoalsScreen()
        .preferredColorScheme(.dark)
}

#Preview("Feed, light") {
    FeedScreen()
}

#Preview("Feed, dark") {
    FeedScreen()
        .preferredColorScheme(.dark)
}

#Preview("Library, light") {
    LibraryScreen()
}

#Preview("Library, dark") {
    LibraryScreen()
        .preferredColorScheme(.dark)
}

#Preview("Drawer, light") {
    DrawerView()
}

#Preview("Drawer, dark") {
    DrawerView()
        .preferredColorScheme(.dark)
}

#Preview("Profile, light") {
    ProfileSheet()
}

#Preview("Profile, dark") {
    ProfileSheet()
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
