import AppIntents

/// Siri, the Shortcuts app and Spotlight: open one screen of Max.
public struct ShowScreenIntent: AppIntent {
    public static var title: LocalizedStringResource { LocalizedStringResource("Open a screen in Max", table: "Intents", bundle: .module) }

    /// The screen is Max's own, so running this brings the app forward.
    public static var openAppWhenRun: Bool { true }

    @Parameter(title: "Screen")
    public var screen: MaxScreen

    public init() {}

    public func perform() async throws -> some IntentResult {
        await MaxDeepLinkInbox.shared.deliver(.show(screen))
        return .result()
    }
}
