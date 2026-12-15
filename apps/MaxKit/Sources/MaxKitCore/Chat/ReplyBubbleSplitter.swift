import Foundation

/// Splits a very long finished assistant reply into at most three display
/// bubbles, each about one screen of the chat area.
///
/// Display only: the stored message stays one message, and joining the
/// parts with a blank line gives the original text back. A reply that fits
/// one screen (the character budget) stays one bubble, however many
/// paragraphs it has; only a reply longer than the budget splits, at
/// blank-line paragraph boundaries, so each part fits within the budget
/// where the blocks allow. A table, code block, list or quote is one
/// indivisible block and never splits inside, so a part holding a block
/// longer than the budget is longer than the budget. The last part takes
/// the rest when three parts cannot hold the reply within the budget.
package enum ReplyBubbleSplitter {
    static let maximumBubbles = 3

    /// How many characters of reply text fit one screen of the chat area:
    /// the visible height (already minus the chrome and the composer) in
    /// body lines, times the bubble's text width in average glyphs, with
    /// a usable fraction for paragraph spacing, bubble padding, headings
    /// and lists rendering taller than plain lines, and the context the
    /// owner keeps on screen. Pure: the caller measures, this decides.
    /// Roughly 550-650 on a 6.1" iPhone and about 1,200 in the Mac's
    /// 720 pt column.
    package static func characterBudget(
        visibleHeight: Double, bubbleWidth: Double, lineHeight: Double,
        averageGlyphWidth: Double
    ) -> Int {
        guard visibleHeight > 0, bubbleWidth > 0, lineHeight > 0, averageGlyphWidth > 0
        else { return 600 }
        let lines = (visibleHeight / lineHeight).rounded(.down)
        let charactersPerLine = (bubbleWidth / averageGlyphWidth).rounded(.down)
        let usable = lines * charactersPerLine * 0.7
        return max(200, Int(usable))
    }

    /// The reply's bubble texts, in order. One part when the reply fits
    /// the budget, is a single block, or has nothing to split at.
    package static func split(_ text: String, budget: Int) -> [String] {
        guard text.count > budget else { return [text] }
        let blocks = blocks(in: text)
        guard blocks.count > 1 else { return [text] }
        let total = blocks.reduce(0) { $0 + $1.count } + 2 * (blocks.count - 1)
        let count = min(maximumBubbles, (total + budget - 1) / budget)
        guard count > 1 else { return [text] }
        return partition(blocks, into: count, budget: budget)
            .map { $0.joined(separator: "\n\n") }
    }

    /// How long the typing dots stand in for a part of this length before
    /// it shows: a second to a second and a half, longer parts longer.
    package static func revealDelay(forPartOfLength length: Int) -> Duration {
        let seconds = min(1.5, 1.0 + Double(length) / 2400)
        return .milliseconds(Int(seconds * 1000))
    }

    // MARK: - Blocks

    /// The reply as indivisible blocks of source text. Paragraphs split at
    /// blank lines; a fenced code block, a table, a list (loose items
    /// included) and a quote each stay whole across their blank lines.
    package static func blocks(in text: String) -> [String] {
        var blocks: [String] = []
        var current: [String] = []
        var kind: BlockKind?
        var inFence = false

        func flush() {
            if !current.isEmpty {
                blocks.append(current.joined(separator: "\n"))
                current = []
                kind = nil
            }
        }

        let lines = text.components(separatedBy: "\n")
        for (index, line) in lines.enumerated() {
            let trimmed = line.trimmingCharacters(in: .whitespaces)
            if inFence {
                current.append(line)
                if trimmed.hasPrefix("```") || trimmed.hasPrefix("~~~") {
                    inFence = false
                    flush()
                }
                continue
            }
            if trimmed.isEmpty {
                // A blank line ends a paragraph, table or quote. Inside a
                // list it only ends the list when what follows is not
                // another item.
                if (kind == .list && nextNonBlankIsListItem(lines, after: index))
                    || (kind == .quote && nextNonBlankIsQuote(lines, after: index))
                {
                    current.append(line)
                } else {
                    flush()
                }
                continue
            }
            let lineKind = BlockKind(of: trimmed)
            if lineKind == .fence {
                flush()
                current = [line]
                kind = .fence
                inFence = true
                continue
            }
            if let kind, !kind.continues(with: lineKind, line: line) {
                flush()
            }
            if current.isEmpty { kind = lineKind }
            current.append(line)
        }
        flush()
        return blocks
    }

    private static func nextNonBlankIsListItem(_ lines: [String], after index: Int) -> Bool {
        for line in lines[(index + 1)...] {
            let trimmed = line.trimmingCharacters(in: .whitespaces)
            if trimmed.isEmpty { continue }
            return BlockKind(of: trimmed) == .list
        }
        return false
    }

    private static func nextNonBlankIsQuote(_ lines: [String], after index: Int) -> Bool {
        for line in lines[(index + 1)...] {
            let trimmed = line.trimmingCharacters(in: .whitespaces)
            if trimmed.isEmpty { continue }
            return BlockKind(of: trimmed) == .quote
        }
        return false
    }

    private enum BlockKind: Equatable {
        case paragraph
        case fence
        case table
        case list
        case quote
        case heading

        init(of trimmedLine: String) {
            if trimmedLine.hasPrefix("```") || trimmedLine.hasPrefix("~~~") {
                self = .fence
            } else if trimmedLine.hasPrefix(">") {
                self = .quote
            } else if trimmedLine.hasPrefix("|") {
                self = .table
            } else if trimmedLine.hasPrefix("#") {
                self = .heading
            } else if Self.isListItem(trimmedLine) {
                self = .list
            } else {
                self = .paragraph
            }
        }

        /// Whether a line of `other` kind belongs to a block of this kind.
        /// A paragraph absorbs plain continuation lines only; a list
        /// absorbs its items and their indented continuations; a table
        /// and a quote absorb their own lines.
        func continues(with other: BlockKind, line: String) -> Bool {
            switch self {
            case .paragraph: other == .paragraph
            case .list: other == .list || line.hasPrefix(" ") || line.hasPrefix("\t")
            case .table: other == .table
            case .quote: other == .quote
            case .heading: other == .paragraph
            case .fence: false
            }
        }

        private static func isListItem(_ trimmedLine: String) -> Bool {
            if trimmedLine.hasPrefix("- ") || trimmedLine.hasPrefix("* ")
                || trimmedLine.hasPrefix("+ ") || trimmedLine == "-"
            {
                return true
            }
            // A numbered item: digits, then "." or ")", then a space.
            var rest = trimmedLine[...]
            while rest.first?.isNumber == true { rest = rest.dropFirst() }
            guard rest.count < trimmedLine.count, let mark = rest.first,
                mark == "." || mark == ")"
            else { return false }
            let after = rest.dropFirst()
            return after.isEmpty || after.first == " "
        }
    }

    // MARK: - Partition

    /// Groups the blocks into `count` bubbles, each within the budget
    /// where the blocks allow and otherwise as even as their lengths
    /// allow, so no bubble ends up a stub next to a wall of text. Every
    /// group holds at least one block; with fewer blocks than bubbles the
    /// reply simply gets fewer bubbles.
    private static func partition(
        _ blocks: [String], into count: Int, budget: Int
    ) -> [[String]] {
        let groups = min(count, blocks.count)
        guard groups > 1 else { return [blocks] }
        let lengths = blocks.map(\.count)
        let target = Double(lengths.reduce(0, +)) / Double(groups)

        // Dynamic programming over (block index, groups left): the cost of
        // a grouping is the squared distance from the target, with a
        // heavy penalty for every character over the budget.
        func cost(ofLength length: Int) -> Double {
            let overflow = Double(max(0, length - budget))
            return pow(Double(length) - target, 2) + 10 * overflow * overflow
        }

        var memo: [String: (cost: Double, cuts: [Int])] = [:]
        func best(from start: Int, groupsLeft: Int) -> (cost: Double, cuts: [Int]) {
            if groupsLeft == 1 {
                let length = lengths[start...].reduce(0, +) + 2 * (blocks.count - start - 1)
                return (cost(ofLength: length), [])
            }
            let key = "\(start)/\(groupsLeft)"
            if let hit = memo[key] { return hit }
            var winner: (cost: Double, cuts: [Int])?
            var length = 0
            // Leave at least one block for each group still to come.
            for end in start..<(blocks.count - groupsLeft + 1) {
                length += lengths[end] + (end > start ? 2 : 0)
                let rest = best(from: end + 1, groupsLeft: groupsLeft - 1)
                let cost = cost(ofLength: length) + rest.cost
                if winner == nil || cost < winner!.cost {
                    winner = (cost, [end + 1] + rest.cuts)
                }
            }
            memo[key] = winner!
            return winner!
        }

        let cuts = [0] + best(from: 0, groupsLeft: groups).cuts + [blocks.count]
        return zip(cuts, cuts.dropFirst()).map { Array(blocks[$0..<$1]) }
    }
}
