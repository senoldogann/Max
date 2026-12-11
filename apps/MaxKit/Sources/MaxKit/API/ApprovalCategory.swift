import Foundation

/// A risky-action category, mirroring the engine's `RiskCategory` without `none`.
///
/// An unknown raw value decodes as `.unknown` instead of failing, so one new
/// category from a newer engine never drops the whole approvals list over
/// REST or breaks the live SSE stream. The card shows an unknown category
/// as a neutral card with only Deny enabled.
public enum ApprovalCategory: Codable, Equatable, Sendable {
    case payment
    case send
    case delete
    case systemSettings
    case unknown(raw: String)

    public init(rawValue: String) {
        switch rawValue {
        case "payment": self = .payment
        case "send": self = .send
        case "delete": self = .delete
        case "system_settings": self = .systemSettings
        default: self = .unknown(raw: rawValue)
        }
    }

    /// The wire value, so an unknown category round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .payment: return "payment"
        case .send: return "send"
        case .delete: return "delete"
        case .systemSettings: return "system_settings"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a category this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }

    /// The label the approval card shows for this category.
    public var label: String {
        switch self {
        case .payment: return String(localized: "Payment", bundle: .module)
        case .send: return String(localized: "Send", bundle: .module)
        case .delete: return String(localized: "Delete", bundle: .module)
        case .systemSettings: return String(localized: "System settings", bundle: .module)
        case .unknown: return String(localized: "Unknown", bundle: .module)
        }
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        self.init(rawValue: try container.decode(String.self))
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        try container.encode(rawValue)
    }
}
