import AppIntents

/// Siri, the Shortcuts app and Spotlight: a question for Max.
///
/// The intent carries no engine work. It hands the question to the app
/// through `MaxDeepLinkInbox`, and the chat sends it with
/// `ChatSession.ask(_:)`, so an ask obeys the same rules as a typed message:
/// it waits while Max is offline and keeps a draft the owner typed.
public struct AskMaxIntent: AppIntent {
    public static var title: LocalizedStringResource { LocalizedStringResource("Ask Max", table: "Intents", bundle: .module) }

    /// The question is for the chat, so running this brings Max forward.
    public static var openAppWhenRun: Bool { true }

    @Parameter(title: "Question")
    public var question: String

    public init() {}

    public func perform() async throws -> some IntentResult {
        guard let asked = MaxQuestion(question) else {
            throw MaxIntentError.emptyQuestion
        }
        await MaxDeepLinkInbox.shared.deliver(.ask(asked))
        return .result()
    }
}
