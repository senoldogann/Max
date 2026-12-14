import Foundation

/// What one stored message is, mirroring the engine's `MessageOut.kind`
/// (task 567): absent on an ordinary message, `scheduled_event` on the
/// user turn a scheduled run appends to its home chat.
///
/// An unknown value from a newer engine decodes as `.unknown` instead of
/// failing the whole transcript, and the message shows as it does today:
/// the owner's bubble with its text.
public enum MessageKind: OpenEnum {
    case scheduledEvent
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "scheduled_event": self = .scheduledEvent
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown kind round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .scheduledEvent: return "scheduled_event"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a kind this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}
