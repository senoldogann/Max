import Foundation

/// One memory document the engine serves. Mirrors the engine's
/// `MemoryFile`. A file this build does not know decodes as `.unknown`
/// with its raw value kept, so a newer engine's document still reads
/// whole instead of failing the reply; the card shows the generic
/// title for it. `allCases` stays the three documents this build lists.
public enum MemoryDocumentFile: OpenEnum, CaseIterable, Identifiable {
    case identity
    case soul
    case memory
    case unknown(String)

    public static let allCases: [MemoryDocumentFile] = [.identity, .soul, .memory]

    public init(rawValue: String) {
        switch rawValue {
        case "identity": self = .identity
        case "soul": self = .soul
        case "memory": self = .memory
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown file round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .identity: return "identity"
        case .soul: return "soul"
        case .memory: return "memory"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a file this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }

    public var id: String { rawValue }

    /// The row title: "Identity", "Soul", "Memory", or the generic
    /// title for a file from a newer engine.
    public var title: String {
        switch self {
        case .identity: return String(localized: "Identity", table: "Memory", bundle: .module)
        case .soul: return String(localized: "Soul", table: "Memory", bundle: .module)
        case .memory: return String(localized: "Memory", table: "Shared", bundle: .module)
        case .unknown: return String(localized: "Unknown", table: "Shared", bundle: .module)
        }
    }

    public var about: String {
        switch self {
        case .identity:
            return String(
                localized: "Who Max is: name, character, vibe and signature. Max changes this file only together with you.",
                table: "Memory",
                bundle: .module
            )
        case .soul:
            return String(
                localized: "Who Max is and how Max works with you. Max tells you when it changes this file.", table: "Memory",
                bundle: .module
            )
        case .memory:
            return String(
                localized: "What Max remembers about you. Max keeps it under its size budget.", table: "Memory",
                bundle: .module
            )
        case .unknown:
            return String(
                localized: "A memory file this version of Max does not know yet.", table: "Memory",
                bundle: .module
            )
        }
    }
}

public struct MemoryDocument: Decodable, Equatable, Sendable {
    public let file: MemoryDocumentFile
    public let content: String
    public let sha256: String
    public let bytes: Int
    public let budgetBytes: Int?
    public let updatedAt: String

    enum CodingKeys: String, CodingKey {
        case file, content, sha256, bytes
        case budgetBytes = "budget_bytes"
        case updatedAt = "updated_at"
    }
}

/// The first line of a document, for its profile row: the first
/// non-empty line, trimmed, without a heading's `#` marks, a list
/// marker, or the emphasis and code marks around it, so a spoken
/// label never reads raw Markdown. An empty document says so instead
/// of showing a blank row.
public func memoryFirstLine(content: String) -> String {
    for rawLine in content.components(separatedBy: .newlines) {
        var line = rawLine.trimmingCharacters(in: .whitespaces)
        let level = line.prefix(while: { $0 == "#" }).count
        if (1...6).contains(level), line.dropFirst(level).first == " " {
            line = String(line.dropFirst(level + 1))
                .trimmingCharacters(in: .whitespaces)
        }
        for marker in ["- ", "* ", "• "] where line.hasPrefix(marker) {
            line = String(line.dropFirst(marker.count))
                .trimmingCharacters(in: .whitespaces)
        }
        line = line.trimmingCharacters(in: CharacterSet(charactersIn: "*_`"))
        if !line.isEmpty {
            return line
        }
    }
    return String(localized: "This file is empty.", table: "Memory", bundle: .module)
}

/// "Updated …" for a document's `updated_at`, in the activity rows'
/// relative words. Nil when the timestamp does not parse, so the row
/// shows no time rather than a raw timestamp.
public func memoryUpdatedText(
    updatedAt: String, now: Date, calendar: Calendar, locale: Locale
) -> String? {
    guard let date = memoryDocumentDate(updatedAt: updatedAt) else {
        return nil
    }
    return String(
        localized: LocalizedStringResource(
            "Updated \(relativeTimeText(date, now: now, calendar: calendar, locale: locale))", table: "Memory",
            locale: locale, bundle: .module
        )
    )
}

/// The `dd.MM.yy` date on a Soul or Memory card, in the calendar's
/// time zone. Nil when the timestamp does not parse, so the card
/// shows no date rather than a raw timestamp.
public func memoryCardDateText(updatedAt: String, calendar: Calendar) -> String? {
    guard let date = memoryDocumentDate(updatedAt: updatedAt) else {
        return nil
    }
    let parts = calendar.dateComponents([.day, .month, .year], from: date)
    guard let day = parts.day, let month = parts.month, let year = parts.year else {
        return nil
    }
    return String(format: "%02d.%02d.%02d", day, month, year % 100)
}

private func memoryDocumentDate(updatedAt: String) -> Date? {
    parseISO8601Date(updatedAt)
}

/// The filled Name line of IDENTITY.md, or nil while it is a
/// placeholder: the one source for the name the profile shows,
/// mirroring the engine's `identity_name`.
public func identityName(content: String) -> String? {
    for line in content.components(separatedBy: .newlines) {
        guard let value = identityNameValue(line: line) else { continue }
        let cleaned = value.trimmingCharacters(in: CharacterSet(charactersIn: "*_` "))
        if cleaned.isEmpty || (cleaned.hasPrefix("(") && cleaned.hasSuffix(")")) {
            return nil
        }
        return cleaned
    }
    return nil
}

/// `content` with its Name line set to `name`, added when missing.
/// Only that line changes, so a rename in the profile and the file
/// stay one source; mirrors the engine's `with_identity_name`.
public func withIdentityName(content: String, name: String) -> String {
    var lines = content.components(separatedBy: "\n")
    for index in lines.indices {
        if let prefix = identityNamePrefix(line: lines[index]) {
            lines[index] = "\(prefix) \(name.trimmingCharacters(in: .whitespaces))"
            return lines.joined(separator: "\n")
        }
    }
    let base = content.hasSuffix("\n") || content.isEmpty ? content : content + "\n"
    return base + "- **Name:** \(name.trimmingCharacters(in: .whitespaces))\n"
}

private func identityNamePrefix(line: String) -> String? {
    var rest = line.trimmingCharacters(in: .whitespaces)
    if rest.hasPrefix("- ") || rest.hasPrefix("* ") {
        rest = String(rest.dropFirst(2)).trimmingCharacters(in: .whitespaces)
    }
    guard rest.hasPrefix("**Name:**") else { return nil }
    let marker = line.range(of: "**Name:**")
    guard let marker else { return nil }
    return String(line[..<marker.upperBound])
}

private func identityNameValue(line: String) -> String? {
    guard let prefix = identityNamePrefix(line: line) else { return nil }
    return String(line.dropFirst(prefix.count))
}
