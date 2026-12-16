import Foundation
import MaxKitShare
import Synchronization

/// The engine calls the drain makes; tests pass fakes (task 444).
public struct ShareDrainCalls: Sendable {
    public let createConversation: @Sendable () async throws -> String
    /// One kept file, as bytes or as the file to upload from disk
    /// (a video is never loaded, task 444).
    public let upload: @Sendable (UUID, String, SharedFile, ShareKeptFile) async throws -> Void
    public let send: @Sendable (String, String, UUID, [UUID]) async throws -> Void

    /// Against one client; the send always carries the message id.
    public static func live(_ client: MaxClient) -> ShareDrainCalls {
        ShareDrainCalls(
            createConversation: { try await client.createConversation(title: nil).id },
            upload: { id, conversationID, file, kept in
                switch kept {
                case .data(let data):
                    try await client.uploadAttachment(
                        id: id, conversationID: conversationID,
                        filename: file.name, data: data,
                        contentType: file.contentType, progress: { _ in })
                case .file(let url):
                    try await client.uploadAttachment(
                        id: id, conversationID: conversationID,
                        filename: file.name, fileURL: url,
                        contentType: file.contentType, progress: { _ in })
                }
            },
            send: { conversationID, text, messageID, attachmentIDs in
                _ = try await client.sendMessage(
                    conversationID: conversationID, text: text,
                    attachmentIDs: attachmentIDs.map { $0.uuidString.lowercased() },
                    messageID: messageID)
            }
        )
    }
}

/// What one drain did, by payload id, for the app to refresh from.
public struct ShareDrainReport: Equatable, Sendable {
    public var sent: [UUID] = []  // sent and removed
    public var refused: [UUID] = []  // kept for the row
    /// Corrupt state or missing file; fresh ids could duplicate.
    public var blocked: [UUID] = []
    /// Transient failure or no current chat; next trigger retries.
    public var deferred = false
}

/// Sends the share inbox, oldest first, one flight at a time
/// (task 444). State is persisted before the first upload, so a
/// lost answer replays with the same ids. Refused shares are
/// recorded and skipped; transient failures stop the drain.
/// One instance per app; triggers are the wiring's.
public actor ShareDrain {
    private let inbox: ShareInbox
    private let calls: ShareDrainCalls
    private let currentConversationID: @Sendable () async -> String?
    private var flight: Task<ShareDrainReport, Never>?
    /// Created chats not yet in saved state, by payload id.
    private var createdChats: [UUID: String] = [:]
    /// Set when unpairing or the owner erase clears the inbox:
    /// this drain then stops before its next upload or send, so
    /// a share never lands in the next pairing or the erased
    /// engine. Nonisolated, so the clear sets it at once.
    private let cancelled = Mutex(false)

    nonisolated func cancel() {
        cancelled.withLock { $0 = true }
    }

    private var isCancelled: Bool { cancelled.withLock { $0 } }

    public init(inbox: ShareInbox, calls: ShareDrainCalls,
                currentConversationID: @escaping @Sendable () async -> String?) {
        self.inbox = inbox
        self.calls = calls
        self.currentConversationID = currentConversationID
    }

    /// Drains once; a concurrent call waits, then drains again.
    public func drain() async -> ShareDrainReport {
        if let flight {
            _ = await flight.value
            return await drain()
        }
        let flight = Task { await self.run() }
        self.flight = flight
        return await flight.value
    }

    private func run() async -> ShareDrainReport {
        defer { flight = nil }  // waiters never see a finished flight
        var report = ShareDrainReport()
        for payload in inbox.pending() {
            if isCancelled {
                report.deferred = true
                return report
            }
            switch await send(payload) {
            case .sent: report.sent.append(payload.id)
            case .refused: report.refused.append(payload.id)
            case .blocked: report.blocked.append(payload.id)
            case .skipped: report.deferred = true
            case .deferred:
                report.deferred = true
                return report
            }
        }
        return report
    }

    private enum Outcome { case sent, refused, blocked, skipped, deferred }

    private func send(_ payload: SharePayload) async -> Outcome {
        if payload.isEmpty {
            inbox.remove(payload)
            return .sent
        }
        let state: ShareDrainState
        do {
            if let kept = try inbox.drainState(for: payload) {
                guard kept.matches(payload), !kept.conversationID.isEmpty
                else { return .blocked }
                if kept.refusal != nil { return .refused }
                state = kept
            } else {
                let conversationID: String
                switch payload.target {
                case .newChat:
                    // Not idempotent: a crash can orphan an empty chat.
                    if let created = createdChats[payload.id] {
                        conversationID = created
                    } else {
                        guard let created = try? await calls.createConversation(),
                            !created.isEmpty
                        else { return .deferred }
                        createdChats[payload.id] = created
                        conversationID = created
                    }
                case .currentChat:
                    // No chat open yet: skip, keep draining.
                    guard let current = await currentConversationID(),
                        !current.isEmpty
                    else { return .skipped }
                    conversationID = current
                }
                state = ShareDrainState(payload: payload, conversationID: conversationID)
                // Before the first upload: a retry reuses these ids.
                try inbox.saveDrainState(state, for: payload)
                createdChats[payload.id] = nil
            }
        } catch is CancellationError {
            return .deferred
        } catch {
            // Undecodable or unwritable state: sending could duplicate.
            return .blocked
        }
        guard !isCancelled else { return .deferred }
        for (file, id) in zip(payload.files, state.attachmentIDs) {
            guard let url = try? inbox.fileURL(for: file, in: payload)
            else { return .blocked }
            var file = file
            // Only an image is read, to convert it; every other file,
            // a video above all, uploads from its kept file. The sheet
            // converts images before keeping them; this is the guard
            // for a share kept before that landed, so a HEIC in the
            // inbox still sends as JPEG. A picture that cannot convert
            // is refused, never retried forever.
            var kept = ShareKeptFile.file(url)
            if ShareFileKind.of(name: file.name, contentType: file.contentType) == .image {
                guard let data = try? Data(contentsOf: url),
                    let image = try? normalizedShareImage(data)
                else {
                    return record(
                        ShareRefusal(code: .unsupportedType, retryable: false),
                        state: state, payload: payload
                    )
                }
                file.name = shareImageName(file.name, isJPEG: image.isJPEG)
                file.contentType = image.contentType
                kept = .data(image.data)
            }
            do {
                try await calls.upload(id, state.conversationID, file, kept)
            } catch {
                return refuse(error, phase: .upload, state: state, payload: payload)
            }
        }
        guard !isCancelled else { return .deferred }
        do {
            try await calls.send(state.conversationID, payload.messageText,
                                 state.messageID, state.attachmentIDs)
        } catch {
            return refuse(error, phase: .send, state: state, payload: payload)
        }
        inbox.remove(payload)
        return .sent
    }

    private enum Phase { case upload, send }

    /// Records a refusal and skips the share, or defers the drain
    /// when the failure may pass. Only the code is stored.
    private func refuse(
        _ error: Error, phase: Phase, state: ShareDrainState, payload: SharePayload
    ) -> Outcome {
        guard case .http(let status, let body) = error as? MaxClientError
        else { return .deferred }
        let refusal: ShareRefusal
        // The engine's machine code decides (task 672); the
        // English sentence beside it is never matched. The 413
        // codes predate the 422 ones and keep their names.
        switch EngineRefusalEnvelope.code(in: body) {
        case "provider_refused":
            refusal = ShareRefusal(code: .providerRefused, retryable: true)
        case "unsupported_type":
            refusal = ShareRefusal(code: .unsupportedType, retryable: false)
        case "unavailable":
            refusal = ShareRefusal(code: .unavailable, retryable: false)
        case "too_large", "attachment_too_large", "attachment_too_many_pages",
            "attachment_image_too_large", "attachment_message_too_large",
            "attachment_message_too_many_pages":
            refusal = ShareRefusal(code: .tooLarge, retryable: false)
        default:
            // No code: an engine older than task 672, or a refusal
            // the status already names (404, 409, 413). The status
            // decides. A codeless send 422 reads as the retryable
            // provider refusal: the uploads just landed in this
            // chat, so unavailable is the unlikely reading, and a
            // permanent refusal would take Try again away from a
            // share a provider switch can still send; retrying an
            // unavailable one only refuses again, Dismiss stays.
            switch (phase, status) {
            case (_, 413):
                refusal = ShareRefusal(code: .tooLarge, retryable: false)
            case (.upload, 422):
                refusal = ShareRefusal(code: .unsupportedType, retryable: false)
            case (.send, 422):
                refusal = ShareRefusal(code: .providerRefused, retryable: true)
            case (_, 404), (_, 409):
                refusal = ShareRefusal(code: .unavailable, retryable: false)
            default:
                return .deferred
            }
        }
        return record(refusal, state: state, payload: payload)
    }

    /// Keeps a refusal with the payload and skips the share.
    private func record(
        _ refusal: ShareRefusal, state: ShareDrainState, payload: SharePayload
    ) -> Outcome {
        var refused = state
        refused.refusal = refusal
        // A failed write just refuses again next drain.
        try? inbox.saveDrainState(refused, for: payload)
        return .refused
    }
}

/// The coded refusal an upload or send error carries in its
/// detail (task 672): `{"detail": {"code": …, "error": …}}`.
/// The code is optional in the decode, so an older engine's
/// sentence-only detail reads as no code and the status decides;
/// listed in optional-response-fields.json.
struct EngineRefusalEnvelope: Decodable {
    struct Detail: Decodable {
        let code: String?
    }

    let detail: Detail?

    static func code(in body: String) -> String? {
        try? JSONDecoder().decode(Self.self, from: Data(body.utf8)).detail?.code
    }
}
