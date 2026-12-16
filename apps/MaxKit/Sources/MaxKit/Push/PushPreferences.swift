import Foundation

/// The four pushes the owner can switch on or off, in screen order (task 334).
public enum PushPreferenceKind: String, Codable, CaseIterable, Sendable, Equatable {
    case approval, finished, blocked, question
}

/// Why a switch cannot move now, as `GET /v1/push-preferences` names it.
public enum PushLockReason: String, Codable, Sendable, Equatable {
    case approvalWaiting = "approval_waiting"
}

/// One switch: its saved value, and why it cannot move when it cannot.
public struct PushPreference: Identifiable, Equatable, Sendable, Codable {
    public var id: PushPreferenceKind { kind }
    public let kind: PushPreferenceKind
    public let enabled: Bool
    public let locked: PushLockReason?
    public init(kind: PushPreferenceKind, enabled: Bool, locked: PushLockReason?) {
        self.kind = kind
        self.enabled = enabled
        self.locked = locked
    }
}

/// Every switch, in the order the engine sends and the screen shows them.
public struct PushPreferences: Equatable, Sendable, Codable {
    public let kinds: [PushPreference]
    public init(kinds: [PushPreference]) { self.kinds = kinds }
}

/// The engine's 409 `approval_waiting` refusal to turn the approval push off.
public struct PushPreferenceLocked: Error, Equatable, Sendable {
    public let kind: PushPreferenceKind
    public let reason: PushLockReason
    public init(kind: PushPreferenceKind, reason: PushLockReason) {
        self.kind = kind
        self.reason = reason
    }
}
