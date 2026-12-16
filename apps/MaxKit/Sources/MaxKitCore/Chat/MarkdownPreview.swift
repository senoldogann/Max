import Foundation

/// A display-only excerpt. A cut through bold can lose its closing marker;
/// ambiguous single markers need a pair. Standalone `__word__` looks
/// like bold; use code ticks for literal identifiers. Keep the original for Chat.
public func markdownPreview(_ source: String) -> String {
    var lines: [String] = []
    var fence: Substring?
    let rows = source.split(whereSeparator: \.isNewline).map { $0.drop(while: \.isWhitespace) }
    var nextNumber = 1
    for (index, line) in rows.enumerated() {
        if let closing = fence {
            if line.hasPrefix(closing) && line.dropFirst(closing.count).allSatisfy({ $0 == closing.first || $0.isWhitespace }) {
                fence = nil
            } else {
                lines.append(String(line))
            }
        } else if rows.count > 1, let mark = line.first, mark == "`" || mark == "~",
            case let ticks = line.prefix(while: { $0 == mark }), ticks.count >= 3,
            !line.dropFirst(ticks.count).contains(mark)
        {
            fence = ticks
        } else {
            // A dotted number could be a day or an amount. Require an
            // actual 1., 2. sequence before discarding numbered prefixes.
            let prefix = "\(nextNumber). "
            if line.hasPrefix(prefix),
                nextNumber > 1 || index + 1 < rows.count && rows[index + 1].hasPrefix("2. ")
            {
                lines.append(previewInline(previewBody(line.dropFirst(prefix.count))))
                nextNumber += 1
            } else {
                nextNumber = 1
                lines.append(previewInline(previewBody(line)))
            }
        }
    }
    return lines.joined(separator: " ").split(whereSeparator: \.isWhitespace).joined(separator: " ")
}

/// Match Chat's marker boundaries: #123 and years are not headings or list items.
private func previewBody(_ line: Substring) -> Substring {
    var body = line
    while body.first == ">", body.dropFirst().first?.isWhitespace == true {
        body = body.dropFirst().drop(while: \.isWhitespace)
    }
    if let mark = body.first, "-_*".contains(mark), body.count >= 3,
        body.allSatisfy({ $0 == mark || $0.isWhitespace }) { return "" }
    let digits = body.prefix { $0.isASCII && $0.isNumber }
    let rest = body.dropFirst(digits.count)
    if let mark = rest.first, rest.dropFirst().first?.isWhitespace == true,
        digits.isEmpty ? "-*+•".contains(mark) : digits.count <= 3 && mark == ")"
    {
        body = rest.dropFirst().drop(while: \.isWhitespace)
        if ["[ ]", "[x]", "[X]"].contains(String(body.prefix(3))), body.dropFirst(3).first?.isWhitespace == true {
            body = body.dropFirst(3).drop(while: \.isWhitespace)
        }
    }
    let hashes = body.prefix { $0 == "#" }
    if (1...6).contains(hashes.count), body.dropFirst(hashes.count).first?.isWhitespace == true {
        body = body.dropFirst(hashes.count)
        let closing = body.reversed().prefix { $0 == "#" }.count
        if body.dropLast(closing).last?.isWhitespace == true { body = body.dropLast(closing) }
    }
    return body
}

private func previewInline(_ line: Substring) -> String {
    var text = line
    var plain = ""
    var code = 0
    var segments: [String] = []
    var paired: [Character: Int] = [:]
    var urlClosingMarker: String.Index?
    while let mark = text.first {
        if mark == "`" {
            let ticks = text.prefix { $0 == mark }.count
            if code == 0 { code = ticks }
            else if code == ticks { code = 0 }
            else { plain += text.prefix(ticks) }
            text = text.dropFirst(ticks)
        } else if code > 0 {
            plain.append(text.removeFirst())
        } else if mark == "\\", let literal = text.dropFirst().first, "\\`*_[]!~".contains(literal) {
            plain.append(literal)
            text = text.dropFirst(2)
        } else if text.hasPrefix("https://") || text.hasPrefix("http://") {
            let token = text.prefix { !$0.isWhitespace }
            let url = previewURL(token, after: line[..<text.startIndex])
            if url.endIndex != token.endIndex { urlClosingMarker = url.endIndex }
            plain += url
            text = text[url.endIndex...]
        } else if (mark == "[" || mark == "!"), let link = previewLink(text) {
            plain += previewInline(link.label)
            text = link.rest
        } else if mark == "_", let literal = dottedDunder(text, after: line[..<text.startIndex]) {
            plain += literal
            text = text[literal.endIndex...]
        } else if "*_~".contains(mark) {
            let run = text.prefix { $0 == mark }
            let previous = text.startIndex == line.startIndex ? nil : line[line.index(before: text.startIndex)]
            text = text[run.endIndex...]
            let dialCode = run == "*" && text.drop(while: \.isNumber).first == "#"
            if dialCode || run.startIndex != urlClosingMarker && !isEmphasis(run, previous, text.first) {
                paired[mark] = nil
                plain += run
            } else if run.count == 1 {
                // Keep the opener until a matching closer is actually seen.
                if previous?.isWhitespace == false, let slot = paired.removeValue(forKey: mark) {
                    segments[slot] = ""
                } else if text.first?.isWhitespace == false {
                    segments.append(plain)
                    paired[mark] = segments.count
                    segments.append(String(mark))
                    plain = ""
                } else {
                    plain += run
                }
            }
        } else {
            plain.append(text.removeFirst())
        }
    }
    return segments.joined() + plain
}

/// Preserve forms like __init__.py and pkg.__version__ without treating
/// standalone __word__ as anything other than bold.
private func dottedDunder(_ text: Substring, after prefix: Substring) -> Substring? {
    guard text.hasPrefix("__") else { return nil }
    let token = text.prefix { $0.isASCII && ($0.isLetter || $0.isNumber || $0 == "_") }
    guard token.count > 4, token.hasSuffix("__"),
        token.dropFirst(2).first?.isLetter == true
    else { return nil }
    let suffix = text[token.endIndex...]
    if suffix.first == ".", let next = suffix.dropFirst().first, next.isASCII && next.isLetter { return token }
    if prefix.last == ".", let previous = prefix.dropLast().last, previous.isASCII,
        previous.isLetter || previous.isNumber || previous == "_"
    {
        return token
    }
    return nil
}

/// Leave path and query punctuation alone, except for a matching wrapper.
private func previewURL(_ url: Substring, after prefix: Substring) -> Substring {
    guard let mark = prefix.last, "*_~".contains(mark) else { return url }
    let count = prefix.reversed().prefix { $0 == mark }.count
    let tail = url.reversed().prefix { ".,!?;:)".contains($0) }.count
    let body = url.dropLast(tail)
    guard body.hasSuffix(prefix.suffix(count)) else { return url }
    return body.dropLast(count)
}

private func isEmphasis(_ run: Substring, _ left: Character?, _ right: Character?) -> Bool {
    if run == "~" || right == "/" || left == "/" { return false }
    if run == "*", right == ".", left?.isWhitespace != false { return false }
    if left?.isWhitespace != false && right?.isWhitespace != false { return left == nil || right == nil }
    let open = left == nil || left?.isWhitespace == true || left?.isPunctuation == true
    let close = right == nil || right?.isWhitespace == true || right?.isPunctuation == true
    return open && right?.isWhitespace == false || close && left?.isWhitespace == false
}

/// A label cannot contain another opening bracket, so parsing it cannot recur.
/// A cut inside the destination keeps the label but no partial URL.
private func previewLink(_ text: Substring) -> (label: Substring, rest: Substring)? {
    let link = text.first == "!" ? text.dropFirst() : text
    guard link.first == "[" else { return nil }
    let label = link.dropFirst().prefix { $0 != "]" && $0 != "[" }
    var rest = link[label.endIndex...]
    guard rest.hasPrefix("](") else { return nil }
    rest = rest.dropFirst(2)
    var depth = 1
    while let character = rest.popFirst() {
        if character == "\\" { _ = rest.popFirst() }
        if character == "(" { depth += 1 }
        if character == ")" { depth -= 1 }
        if depth == 0 { break }
    }
    return (label, rest)
}
