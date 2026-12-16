import Foundation

/// A question for Max that came from outside the app: Siri, the Shortcuts
/// app or a `max://ask` link.
///
/// The value is trimmed and never empty, so nothing that holds one has to
/// check it again. Text that is only whitespace, or longer than
/// `maxLength`, is not a question the owner meant to ask and has no value.
public struct MaxQuestion: Equatable, Sendable {

    /// The longest question a link or an intent may carry.
    ///
    /// A spoken question is a sentence or two. A longer payload is a paste,
    /// and the composer is the place for that, not a URL or a Siri phrase.
    public static let maxLength = 2_000

    /// The question, trimmed of the whitespace around it.
    public let text: String

    /// `nil` for empty text, whitespace only, or text past `maxLength`.
    public init?(_ raw: String) {
        let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty, trimmed.count <= Self.maxLength else { return nil }
        text = trimmed
    }
}
