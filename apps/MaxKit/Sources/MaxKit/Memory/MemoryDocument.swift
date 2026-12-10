import Foundation

public enum MemoryDocumentFile: String, CaseIterable, Identifiable, Sendable, Codable {
    case soul
    case memory

    public var id: String { rawValue }

    /// The row title: "Soul" or "Memory".
    public var title: String {
        switch self {
        case .soul: return String(localized: "Soul", bundle: .module)
        case .memory: return String(localized: "Memory", bundle: .module)
        }
    }

    public var name: String {
        switch self {
        case .soul: "SOUL.md"
        case .memory: "MEMORY.md"
        }
    }

    public var about: String {
        switch self {
        case .soul:
            return String(
                localized: "Who Max is and how Max works with you. Max tells you when it changes this file.",
                bundle: .module
            )
        case .memory:
            return String(
                localized: "What Max remembers about you. Max keeps it under its size budget.",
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

/// A compact label using Max's 1,024-byte KB unit.
public func memorySizeLine(bytes: Int, budgetBytes: Int?, locale: Locale) -> String {
    func format(_ count: Int) -> String {
        if count < 1024 {
            return String(localized: LocalizedStringResource("\(count) bytes", locale: locale, bundle: .module))
        }
        let number = (Double(count) / 1024).formatted(
            .number.precision(.fractionLength(0...1)).locale(locale)
        )
        return "\(number) KB"
    }
    guard let budgetBytes else { return format(bytes) }
    return String(
        localized: LocalizedStringResource(
            "\(format(bytes)) of \(format(budgetBytes))", locale: locale, bundle: .module
        )
    )
}

/// The first line of a document, for its profile row: the first
/// non-empty line, trimmed, without a heading's `#` marks. An empty
/// document says so instead of showing a blank row.
public func memoryFirstLine(content: String) -> String {
    for rawLine in content.components(separatedBy: .newlines) {
        var line = rawLine.trimmingCharacters(in: .whitespaces)
        let level = line.prefix(while: { $0 == "#" }).count
        if (1...6).contains(level), line.dropFirst(level).first == " " {
            line = String(line.dropFirst(level + 1))
                .trimmingCharacters(in: .whitespaces)
        }
        if !line.isEmpty {
            return line
        }
    }
    return String(localized: "This file is empty.", bundle: .module)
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
            "Updated \(relativeTimeText(date, now: now, calendar: calendar, locale: locale))",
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
    let fractional = ISO8601DateFormatter()
    fractional.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
    let whole = ISO8601DateFormatter()
    whole.formatOptions = [.withInternetDateTime]
    return fractional.date(from: updatedAt) ?? whole.date(from: updatedAt)
}
