import Foundation

/// The complete sentences in a streamed reply that are ready to speak, plus
/// the unfinished tail to keep buffering.
///
/// Pure. The caller keeps `rest`, appends the next text delta to it and calls
/// again; with `isFinal` the tail is flushed as a last sentence and `rest`
/// comes back empty. Sentences are plain text for speech: Markdown emphasis,
/// links, headings and list markers are stripped, and a fenced code block is
/// replaced by one spoken line instead of being read out.
///
/// A sentence ends at `.`, `!`, `?` or `…` followed by whitespace (or the end
/// of the text when final), or at a blank line. Decimals (`3.5`), common
/// abbreviations (`e.g.`, `Dr.`, `örn.`, `vb.`) and URLs do not split.
public func speakableSentences(
    buffer: String, isFinal: Bool
) -> (sentences: [String], rest: String) {
    let (text, heldCode) = replacingCodeBlocks(in: buffer, isFinal: isFinal)
    let result = splitSentences(in: strippingMarkdown(text), isFinal: isFinal && heldCode == nil)
    guard let heldCode else { return result }
    return (result.sentences, result.rest + heldCode)
}

// MARK: - Code blocks

/// The buffer with each fenced code block replaced by the spoken placeholder.
/// An unclosed fence in a non-final buffer is held back raw, so a code block
/// that is still streaming is neither spoken nor lost.
private func replacingCodeBlocks(
    in buffer: String, isFinal: Bool
) -> (text: String, heldCode: String?) {
    guard let fence = buffer.range(of: "```") else { return (buffer, nil) }
    let before = String(buffer[..<fence.lowerBound])
    let afterFence = buffer[fence.upperBound...]
    let placeholder = "\n\n\(codePlaceholder(for: buffer))\n\n"
    guard let closing = afterFence.range(of: "```") else {
        if isFinal {
            return (before + placeholder, nil)
        }
        return (before, String(buffer[fence.lowerBound...]))
    }
    let rest = String(afterFence[closing.upperBound...])
    let tail = replacingCodeBlocks(in: rest, isFinal: isFinal)
    return (before + placeholder + tail.text, tail.heldCode)
}

/// The placeholder line in the reply's language. The reply is Turkish when it
/// carries Turkish letters or common Turkish words; otherwise English.
private func codePlaceholder(for text: String) -> String {
    let turkishLetters: Set<Character> = ["ç", "ş", "ğ", "İ", "ı"]
    let turkishWords: Set<String> = ["bir", "ve", "için", "kodu", "sohbete", "yazdım", "bu", "çok"]
    let words = text.lowercased().split(whereSeparator: { !$0.isLetter }).map(String.init)
    if text.contains(where: { turkishLetters.contains($0) })
        || words.contains(where: { turkishWords.contains($0) })
    {
        return "Kodu sohbete yazdım."
    }
    return "I put the code in the chat."
}

// MARK: - Markdown

/// The text with Markdown a voice should not read out removed. Line markers
/// (headings, quotes, bullets) go first, then inline emphasis and links.
private func strippingMarkdown(_ text: String) -> String {
    let lines = text.split(separator: "\n", omittingEmptySubsequences: false).map { line in
        strippingLineMarkers(String(line))
    }
    var result = lines.joined(separator: "\n")
    let inline: [(pattern: String, template: String)] = [
        (#"!\[([^\]]*)\]\([^)]*\)"#, "$1"),
        (#"\[([^\]]+)\]\([^)]*\)"#, "$1"),
        (#"\*\*([^*]+)\*\*"#, "$1"),
        (#"__([^_]+)__"#, "$1"),
        (#"~~([^~]+)~~"#, "$1"),
        (#"`([^`]+)`"#, "$1"),
        (#"\*([^*]+)\*"#, "$1"),
        (#"\b_([^_]+)_\b"#, "$1"),
        (#"<[^>]+>"#, ""),
    ]
    for rule in inline {
        result = result.replacingOccurrences(
            of: rule.pattern, with: rule.template, options: .regularExpression
        )
    }
    return result
}

private func strippingLineMarkers(_ line: String) -> String {
    if ["---", "***", "___"].contains(line.trimmingCharacters(in: .whitespaces)) {
        return ""
    }
    // Only the leading indent goes: a streamed line's trailing space separates it
    // from the next delta.
    var text = String(line.drop(while: { $0 == " " || $0 == "\t" }))
    let markers = [
        #"^#{1,6}\s+"#, #"^>\s?"#, #"^[-*+]\s+"#, #"^\d+[.)]\s+"#,
    ]
    for marker in markers {
        text = text.replacingOccurrences(
            of: marker, with: "", options: .regularExpression
        )
    }
    return text
}

// MARK: - Splitting

private func splitSentences(
    in text: String, isFinal: Bool
) -> (sentences: [String], rest: String) {
    let characters = Array(text)
    var sentences: [String] = []
    var start = 0
    var index = 0
    while index < characters.count {
        if let end = sentenceEnd(in: characters, at: index, isFinal: isFinal) {
            appendSentence(from: characters, start: start, end: end, to: &sentences)
            start = skippingWhitespace(in: characters, from: end)
            index = start
        } else {
            index += 1
        }
    }
    if isFinal {
        appendSentence(from: characters, start: start, end: characters.count, to: &sentences)
        return (sentences, "")
    }
    // The tail keeps its trailing space: the next delta joins onto it as-is.
    let tail = String(characters[start...])
    let rest = String(tail.drop(while: { $0.isWhitespace }))
    return (sentences, rest)
}

/// The index just past a sentence ending at `index`, or nil when the
/// character there does not end a sentence yet.
private func sentenceEnd(in characters: [Character], at index: Int, isFinal: Bool) -> Int? {
    let character = characters[index]
    if character == "\n" {
        return paragraphEnd(in: characters, at: index)
    }
    guard ".!?…".contains(character) else { return nil }
    var end = index + 1
    // "..." and "?!" are one ending, and closing quotes belong to the sentence.
    while end < characters.count, ".!?".contains(characters[end]) {
        end += 1
    }
    while end < characters.count, "\"'”’)]}".contains(characters[end]) {
        end += 1
    }
    if end == characters.count {
        return isFinal ? end : nil
    }
    guard characters[end].isWhitespace else { return nil }
    if character == ".", isAbbreviation(in: characters, dotAt: index) {
        return nil
    }
    return end
}

/// A blank line ends a sentence even without punctuation, as after a heading
/// or a list item. A single newline does not.
private func paragraphEnd(in characters: [Character], at index: Int) -> Int? {
    var next = index + 1
    while next < characters.count, characters[next] == " " || characters[next] == "\t" {
        next += 1
    }
    guard next < characters.count, characters[next] == "\n" else { return nil }
    return next + 1
}

/// Whether the dot at `index` belongs to an abbreviation or an initial, as in
/// "e.g. this", "Dr. Smith", "örn. elma" or "A. Smith".
private func isAbbreviation(in characters: [Character], dotAt index: Int) -> Bool {
    var start = index
    while start > 0, characters[start - 1].isLetter || characters[start - 1] == "." {
        start -= 1
    }
    let word = String(characters[start..<index]).lowercased()
    if word.count == 1 {
        return true
    }
    let abbreviations: Set<String> = [
        "e.g", "i.e", "vs", "dr", "mr", "mrs", "ms", "prof", "sr", "jr", "st",
        "approx", "etc", "örn", "vb", "bkz", "sn", "no", "cad", "sok", "mah",
    ]
    return abbreviations.contains(word)
}

private func skippingWhitespace(in characters: [Character], from index: Int) -> Int {
    var next = index
    while next < characters.count, characters[next].isWhitespace {
        next += 1
    }
    return next
}

/// Adds the cleaned sentence between `start` and `end`, when it says anything.
private func appendSentence(
    from characters: [Character], start: Int, end: Int, to sentences: inout [String]
) {
    guard start < end else { return }
    let raw = String(characters[start..<end])
    let cleaned = raw.split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
    guard cleaned.contains(where: { $0.isLetter || $0.isNumber }) else { return }
    sentences.append(cleaned)
}
