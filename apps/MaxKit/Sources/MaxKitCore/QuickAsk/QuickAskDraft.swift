import Foundation

/// What the owner has typed in the quick-ask panel, and the question in it.
public struct QuickAskDraft: Equatable, Sendable {
    /// The most one question may hold. A longer paste is cut, so the panel
    /// never has to scroll and one question never grows into a document.
    public static let maxTextLength = 2_000

    /// The text as typed, never longer than `maxTextLength`.
    public private(set) var text: String

    public init(text: String = "") {
        self.text = Self.limited(text)
    }

    /// The question itself: the text without its edges. Newlines inside it
    /// stay, because a question may be two lines.
    public var question: String {
        text.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// True once the text holds a character that is not a space, a newline
    /// or a tab.
    public var canSubmit: Bool {
        !question.isEmpty
    }

    /// What the sink receives, or nil while there is no question.
    public func submission() -> QuickAskSubmission? {
        guard canSubmit else { return nil }
        return QuickAskSubmission(question: question)
    }

    /// Replaces the text, cutting anything past the limit.
    public mutating func setText(_ newText: String) {
        text = Self.limited(newText)
    }

    /// `text` in at most `maxTextLength` characters, counted as the owner
    /// sees them, so an emoji is one character and never half of one.
    public static func limited(_ text: String) -> String {
        guard text.count > maxTextLength else { return text }
        return String(text.prefix(maxTextLength))
    }
}

/// One question on its way from the quick-ask panel to Max.
public struct QuickAskSubmission: Equatable, Sendable, Codable {
    /// The question, without the spaces or newlines around it.
    public let question: String

    public init(question: String) {
        self.question = question
    }
}
