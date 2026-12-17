import Foundation

/// A link into Max, from a browser, a Shortcut or another app.
///
/// Four kinds, each naming exactly one thing:
///
/// - `max://ask?q=<question>` asks Max a question.
/// - `max://compose` opens the chat with the composer focused: where
///   the widget's Ask Max button and the Control Center control land
///   (task 456). It carries no text; the owner types.
/// - `max://show/<screen>` opens a screen.
/// - `max://conversation/<id>?run=<run id>` opens a chat, scrolled to
///   that run when the link names one: where a tapped Live Activity
///   lands (task 617).
///
/// The parser is strict on purpose. A link that opens Max does one clear
/// thing, or nothing at all: an unknown host, a missing or empty question,
/// an unknown screen and a stray path are all refused rather than guessed
/// at.
public enum MaxDeepLink: Equatable, Sendable {
    case ask(MaxQuestion)
    case compose
    case show(MaxScreen)
    case conversation(String, runID: String?)

    /// The scheme both apps register in their `Info.plist`.
    public static let scheme = "max"

    /// The host of the ask link.
    public static let askHost = "ask"

    /// The host of the compose link.
    public static let composeHost = "compose"

    /// The host of the show link.
    public static let showHost = "show"

    /// The host of the conversation link.
    public static let conversationHost = "conversation"

    /// The query item the run id travels in.
    public static let runItem = "run"

    /// The query item the question travels in.
    public static let questionItem = "q"

    /// Whether handling this link needs the chat session: an ask is sent
    /// by the session, a conversation is opened in it and a compose
    /// focuses its composer, while a show only switches the screen.
    public var needsChatSession: Bool {
        switch self {
        case .ask, .compose, .conversation: return true
        case .show: return false
        }
    }

    // MARK: - Reading

    /// The link a URL names; `nil` when it is not one of ours, or does not
    /// say one clear thing.
    public init?(url: URL) {
        guard let components = URLComponents(url: url, resolvingAgainstBaseURL: false),
            components.scheme?.lowercased() == Self.scheme,
            let host = components.host?.lowercased()
        else { return nil }

        switch host {
        case Self.askHost:
            // An ask carries no path: `max://ask/hello` would hide a second
            // spelling of the same link.
            guard components.path.isEmpty || components.path == "/",
                let raw = components.queryItems?
                    .first(where: { $0.name == Self.questionItem })?.value,
                let question = MaxQuestion(raw)
            else { return nil }
            self = .ask(question)
        case Self.composeHost:
            // A compose carries nothing: no path, no query, so there
            // is no second spelling and no text smuggled past the
            // ask link's rules.
            guard components.path.isEmpty || components.path == "/",
                components.queryItems?.isEmpty ?? true
            else { return nil }
            self = .compose
        case Self.showHost:
            guard let screen = Self.screen(in: components.path) else { return nil }
            self = .show(screen)
        case Self.conversationHost:
            guard let link = Self.conversation(in: components) else { return nil }
            self = link
        default:
            return nil
        }
    }

    /// The one screen `path` names, or `nil` when it is not exactly one
    /// known screen. A trailing slash is allowed; anything else is not.
    static func screen(in path: String) -> MaxScreen? {
        let withoutLeadingSlash = path.hasPrefix("/") ? String(path.dropFirst()) : path
        let parts = withoutLeadingSlash.split(separator: "/", omittingEmptySubsequences: true)
        guard parts.count == 1 else { return nil }
        return MaxScreen(rawValue: parts[0].lowercased())
    }

    /// The conversation `components` names: exactly one non-empty path
    /// segment, and no query but an optional non-empty `run`.
    static func conversation(in components: URLComponents) -> MaxDeepLink? {
        let parts = components.path.split(separator: "/", omittingEmptySubsequences: true)
        guard parts.count == 1 else { return nil }
        let items = components.queryItems ?? []
        guard items.allSatisfy({ $0.name == runItem }), items.count <= 1 else { return nil }
        let runID = items.first?.value
        guard runID?.isEmpty != true else { return nil }
        return .conversation(String(parts[0]), runID: runID)
    }

    // MARK: - Writing

    /// The URL for this link.
    public var url: URL {
        switch self {
        case .ask(let question):
            return Self.compose("\(Self.askHost)?\(Self.questionItem)=\(Self.percentEncoded(question.text))")
        case .compose:
            return Self.compose(Self.composeHost)
        case .show(let screen):
            return Self.compose("\(Self.showHost)/\(screen.rawValue)")
        case .conversation(let id, let runID):
            let path = "\(Self.conversationHost)/\(Self.percentEncoded(id))"
            guard let runID else { return Self.compose(path) }
            return Self.compose("\(path)?\(Self.runItem)=\(Self.percentEncoded(runID))")
        }
    }

    private static func compose(_ rest: String) -> URL {
        guard let url = URL(string: "\(scheme)://\(rest)") else {
            preconditionFailure("Max built a link it cannot read back: \(rest)")
        }
        return url
    }

    /// Percent encoding for a question: every character but the RFC 3986
    /// unreserved ASCII set is escaped, so spaces, `&`, `=`, `#`, `+` and
    /// Turkish letters all survive the round trip unchanged.
    ///
    /// The set is spelled out rather than taken from `CharacterSet.alphanumerics`,
    /// which counts letters such as `ü` as allowed and would leave a non-ASCII
    /// byte in the link.
    static func percentEncoded(_ value: String) -> String {
        let allowed = CharacterSet(
            charactersIn: "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"
        )
        return value.addingPercentEncoding(withAllowedCharacters: allowed) ?? ""
    }
}
