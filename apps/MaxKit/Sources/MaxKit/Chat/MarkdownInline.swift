import Foundation

/// Parses the inline Markdown that chat text allows: bold, italic, code and links.
///
/// Block syntax stays literal text, because a bubble must never grow headings or lists.
/// The parser is pure, so the tests cover it without a view.
public enum MarkdownInline {

    /// The text as an `AttributedString` with its inline styles applied.
    ///
    /// Input that the parser rejects comes back as plain text, so a message always renders.
    public static func attributed(_ text: String) -> AttributedString {
        let options = AttributedString.MarkdownParsingOptions(
            interpretedSyntax: .inlineOnlyPreservingWhitespace
        )
        return (try? AttributedString(markdown: text, options: options)) ?? AttributedString(text)
    }

    /// The link destinations in the text, in order.
    public static func links(in text: String) -> [URL] {
        attributed(text).runs.compactMap(\.link)
    }
}
