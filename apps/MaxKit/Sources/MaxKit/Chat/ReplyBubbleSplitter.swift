import Foundation

/// Splits a finished assistant reply into at most three display bubbles.
///
/// Display only: the stored message stays one message, and joining the
/// parts with a blank line gives the original text back. The split happens
/// at blank-line paragraph boundaries; a table, code block, list or quote
/// is one indivisible block and never splits inside. Short paragraphs merge
/// so no bubble is under about `minimumBubbleCharacters`, unless the whole
/// reply is too short to split at all.
enum ReplyBubbleSplitter {
    static let maximumBubbles = 3
    static let minimumBubbleCharacters = 80

    /// The reply's bubble texts, in order. One part when the reply is
    /// short, a single block, or has nothing to split at.
    static func split(_ text: String) -> [String] {
        let blocks = blocks(in: text)
        guard blocks.count > 1 else { return [text] }
        let total = blocks.reduce(0) { $0 + $1.count }
        let count = min(maximumBubbles, total / minimumBubbleCharacters)
        guard count > 1 else { return [text] }
        return partition(blocks, into: count).map { $0.joined(separator: "\n\n") }
    }

    /// How long the typing dots stand in for a part of this length before
    /// it shows: about a second, longer parts a little longer, capped.
    static func revealDelay(forPartOfLength length: Int) -> Duration {
        let seconds = min(1.2, 0.8 + Double(length) / 750)
        return .milliseconds(Int(seconds * 1000))
    }

    // MARK: - Blocks

    /// The reply as indivisible blocks of source text. Paragraphs split at
    /// blank lines; a fenced code block, a table, a list (loose items
    /// included) and a quote each stay whole across their blank lines.
    static func blocks(in text: String) -> [String] {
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

    /// Groups the blocks into `count` bubbles as evenly as their lengths
    /// allow, so no bubble ends up a stub next to a wall of text. Every
    /// group holds at least one block; with fewer blocks than bubbles the
    /// reply simply gets fewer bubbles.
    private static func partition(_ blocks: [String], into count: Int) -> [[String]] {
        let groups = min(count, blocks.count)
        guard groups > 1 else { return [blocks] }
        let lengths = blocks.map(\.count)
        let target = Double(lengths.reduce(0, +)) / Double(groups)

        // Dynamic programming over (block index, groups left): the cost of
        // a grouping is the sum of squared distances from the target.
        var memo: [String: (cost: Double, cuts: [Int])] = [:]
        func best(from start: Int, groupsLeft: Int) -> (cost: Double, cuts: [Int]) {
            if groupsLeft == 1 {
                let length = lengths[start...].reduce(0, +)
                return (pow(Double(length) - target, 2), [])
            }
            let key = "\(start)/\(groupsLeft)"
            if let hit = memo[key] { return hit }
            var winner: (cost: Double, cuts: [Int])?
            var length = 0
            // Leave at least one block for each group still to come.
            for end in start..<(blocks.count - groupsLeft + 1) {
                length += lengths[end]
                let rest = best(from: end + 1, groupsLeft: groupsLeft - 1)
                let cost = pow(Double(length) - target, 2) + rest.cost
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
