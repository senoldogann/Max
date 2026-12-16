import Foundation

/// The stable code a refusal is stored under (task 444): the app
/// localizes it for the "Could not share" row; the engine's English
/// sentence is never stored. An unknown code decodes as itself and
/// shows the generic line.
public struct ShareRefusalCode: RawRepresentable, Codable, Equatable, Sendable {
    public var rawValue: String

    public init(rawValue: String) { self.rawValue = rawValue }

    public init(from decoder: Decoder) throws {
        rawValue = try decoder.singleValueContainer().decode(String.self)
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        try container.encode(rawValue)
    }

    public static let providerRefused = Self(rawValue: "provider_refused")
    public static let tooLarge = Self(rawValue: "too_large")
    public static let unsupportedType = Self(rawValue: "unsupported_type")
    public static let unavailable = Self(rawValue: "unavailable")
}

/// Why maxd refused one share for good, kept with its payload so
/// the "Could not share" row survives a relaunch and the drain skips
/// the payload instead of retrying it on every open (task 444).
public struct ShareRefusal: Codable, Equatable, Sendable {
    public var code: ShareRefusalCode
    /// Whether trying again can succeed: only a provider refusal
    /// can, once the provider changes; the rest stay refused.
    public var retryable: Bool

    public init(code: ShareRefusalCode, retryable: Bool) {
        self.code = code
        self.retryable = retryable
    }
}

/// What the drain decided before first touching the network for one
/// payload, persisted in its inbox folder (`drain.json`) before the
/// first upload. A retry after a crash or lost answer reuses the
/// same conversation, attachment ids (parallel to the files) and
/// message id — the payload's own id — so maxd's idempotent upload
/// and message post make it a replay, never a duplicate (task 444).
public struct ShareDrainState: Codable, Equatable, Sendable {
    public var conversationID: String
    public var messageID: UUID
    public var attachmentIDs: [UUID]
    /// Set when maxd refused the share; nil while it may still send.
    public var refusal: ShareRefusal?

    public init(
        conversationID: String,
        messageID: UUID,
        attachmentIDs: [UUID],
        refusal: ShareRefusal? = nil
    ) {
        self.conversationID = conversationID
        self.messageID = messageID
        self.attachmentIDs = attachmentIDs
        self.refusal = refusal
    }

    /// The state for a payload's first drain attempt: a fresh
    /// attachment id per file, the payload's id as the message id.
    public init(payload: SharePayload, conversationID: String) {
        self.init(
            conversationID: conversationID,
            messageID: payload.id,
            attachmentIDs: payload.files.map { _ in UUID() }
        )
    }

    /// Whether this state still matches the payload it was written
    /// for: the same message id and one attachment id per file.
    public func matches(_ payload: SharePayload) -> Bool {
        messageID == payload.id
            && attachmentIDs.count == payload.files.count
            && Set(attachmentIDs).count == attachmentIDs.count
    }
}

extension ShareInbox {

    /// The drain state for a payload, or nil when the drain has not
    /// started on it. A state file that does not decode throws
    /// instead of reading as absent: fresh ids could duplicate a
    /// share maxd already holds.
    public func drainState(for payload: SharePayload) throws -> ShareDrainState? {
        let url = folder(for: payload.id).appending(path: "drain.json")
        guard FileManager.default.fileExists(atPath: url.path) else { return nil }
        return try JSONDecoder().decode(ShareDrainState.self, from: Data(contentsOf: url))
    }

    /// Keeps the drain state in the payload's folder, atomically. A
    /// state that does not match the payload is refused, so a retry
    /// can never read back ids for other files.
    public func saveDrainState(_ state: ShareDrainState, for payload: SharePayload) throws {
        guard state.matches(payload) else { throw CocoaError(.fileWriteUnknown) }
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys]
        try encoder.encode(state).write(
            to: folder(for: payload.id).appending(path: "drain.json"), options: .atomic
        )
    }
}
