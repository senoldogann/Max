import AppIntents

/// The phrases Siri and the Shortcuts app offer for Max.
///
/// A phrase must contain the app name, which is what ties it to Max in the
/// system's phrase table. The intent titles and the screens are localized;
/// the phrases themselves are English literals, because the metadata macro
/// takes them as literals and Xcode extracts them into the app catalog at
/// build time.
public struct MaxShortcutsProvider: AppShortcutsProvider {
    public static var appShortcuts: [AppShortcut] {
        AppShortcut(
            intent: AskMaxIntent(),
            phrases: [
                "Ask \(.applicationName) a question",
                "Use \(.applicationName) to ask a question",
            ],
            shortTitle: "Ask Max",
            systemImageName: "bubble.left.and.bubble.right"
        )
        AppShortcut(
            intent: ShowScreenIntent(),
            phrases: [
                "Open \(.applicationName)",
                "Open a screen in \(.applicationName)",
            ],
            shortTitle: "Open a screen",
            systemImageName: "macwindow"
        )
    }
}
