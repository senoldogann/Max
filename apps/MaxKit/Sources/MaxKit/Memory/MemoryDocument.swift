import Foundation

public enum MemoryDocumentFile: String, CaseIterable, Identifiable, Sendable, Codable {
    case soul
    case memory

    public var id: String { rawValue }

    public var name: String {
        switch self {
        case .soul: "SOUL.md"
        case .memory: "MEMORY.md"
        }
    }

    public var about: String {
        switch self {
        case .soul: "Who Max is and how Max works with you. Max tells you when it changes this file."
        case .memory: "What Max remembers about you. Max keeps it under its size budget."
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
            return "\(count.formatted(.number.locale(locale))) bytes"
        }
        let number = (Double(count) / 1024).formatted(
            .number.precision(.fractionLength(0...1)).locale(locale)
        )
        return "\(number) KB"
    }
    guard let budgetBytes else { return format(bytes) }
    return "\(format(bytes)) of \(format(budgetBytes))"
}
