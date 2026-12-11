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

    /// Highlight only bare issue/PR references. An explicit link keeps its real destination;
    /// code keeps its own style. A bare number has no repo context and must not invent a URL.
    static func referenceRanges(in attributed: AttributedString) -> [Range<AttributedString.Index>] {
        let plain = String(attributed.characters)
        guard plain.contains("#") else { return [] }
        let matches = referencePattern.matches(in: plain, range: NSRange(plain.startIndex..., in: plain))
        return matches.compactMap { match in
            guard let source = Range(match.range, in: plain),
                let start = AttributedString.Index(source.lowerBound, within: attributed),
                let end = AttributedString.Index(source.upperBound, within: attributed)
            else { return nil }
            let range = start..<end
            return attributed[range].runs.allSatisfy {
                $0.link == nil && $0.inlinePresentationIntent?.contains(.code) != true
            } ? range : nil
        }
    }

    /// A bare `#123` not glued to a word, a path or another `#`. Compiled
    /// once: compiling it on every call cost more than the match itself.
    /// The pattern is a constant the tests exercise, so `try!` cannot trap.
    private static let referencePattern = try! NSRegularExpression(
        pattern: #"(?<![\p{L}\p{N}_#/])#[0-9]+(?![\p{L}\p{N}_])"#
    )

    /// The link destinations in the text, in order.
    public static func links(in text: String) -> [URL] {
        attributed(text).runs.compactMap(\.link)
    }
}
