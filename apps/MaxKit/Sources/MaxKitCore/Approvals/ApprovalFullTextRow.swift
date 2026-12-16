import Foundation

/// Text the owner approves verbatim (task 361), in the optional
/// `full_text` field beside `details` (whose matching row keeps its
/// excerpt); sent only to a declaring client, absent from older ones.
public struct ApprovalFullTextRow: Codable, Equatable, Sendable {
    public var label: String
    public var value: String
    public var sensitive: Bool

    public init(label: String, value: String, sensitive: Bool = false) {
        self.label = label
        self.value = value
        self.sensitive = sensitive
    }

    enum CodingKeys: String, CodingKey { case label, value, sensitive }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        label = try container.decode(String.self, forKey: .label)
        value = try container.decode(String.self, forKey: .value)
        sensitive = try container.decodeIfPresent(Bool.self, forKey: .sensitive) ?? false
    }
}

