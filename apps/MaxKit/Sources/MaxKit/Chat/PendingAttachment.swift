import Foundation

/// One file the owner picked for the composer, as the pickers hand it
/// over: the name it keeps and the bytes as read. Preparation
/// (`AttachmentPreparation.swift`) decides what is actually uploaded.
public struct PickedAttachment: Equatable, Sendable {
    public let name: String
    public let data: Data

    public init(name: String, data: Data) {
        self.name = name
        self.data = data
    }
}

/// One attachment chip in the composer, from pick to send
/// (docs/composer-attachments.md): it prepares, uploads with real
/// progress, and is ready once maxd holds the bytes. A failed chip
/// keeps its place and its bytes, so Try again re-sends the same id
/// and nothing the owner typed or picked is lost.
///
/// The id is the upload id the client chose; maxd stores it in the
/// lowercase form `engineID` spells, which is what the journal and
/// the sent bubble carry.
public struct PendingAttachment: Identifiable, Equatable, Sendable {
    public enum State: Equatable, Sendable {
        case preparing
        case uploading(progress: Double)
        case ready
        case failed(message: String)
    }

    public let id: UUID
    /// The name the chip shows; preparation may change it, as a HEIC
    /// photo becomes the JPEG that is uploaded.
    public internal(set) var name: String
    public internal(set) var kind: AttachmentKind
    /// The size the chip shows: the picked size while preparing, the
    /// prepared size from then on.
    public internal(set) var byteSize: Int
    public internal(set) var state: State
    /// A small JPEG of an image chip for its thumbnail, made during
    /// preparation; nil for a file chip. Internal: the composer
    /// decodes it off the main actor.
    var previewData: Data?
    /// The prepared image's pixel size, for the sent bubble's aspect;
    /// nil for a file.
    var width: Int?
    var height: Int?

    /// Equality ignores `previewData`: the thumbnail arriving (or
    /// being dropped) is not a different chip, and a send captured
    /// before it must not be invalidated by it.
    public static func == (lhs: PendingAttachment, rhs: PendingAttachment) -> Bool {
        lhs.id == rhs.id && lhs.name == rhs.name && lhs.kind == rhs.kind
            && lhs.byteSize == rhs.byteSize && lhs.state == rhs.state
            && lhs.width == rhs.width && lhs.height == rhs.height
    }

    public init(
        id: UUID, name: String, kind: AttachmentKind, byteSize: Int,
        state: State = .preparing, previewData: Data? = nil
    ) {
        self.id = id
        self.name = name
        self.kind = kind
        self.byteSize = byteSize
        self.state = state
        self.previewData = previewData
    }

    /// The id as maxd stores it: the upload route's lowercase uuid.
    var engineID: String { id.uuidString.lowercased() }

    /// maxd holds the bytes; the chip may be sent.
    public var isReady: Bool { state == .ready }

    /// The upload is in flight.
    var isUploading: Bool {
        if case .uploading = state { return true }
        return false
    }

    /// The chip holds Send back: everything picked must be stored
    /// before the message goes, or the run would answer without its
    /// file. A failed chip blocks too, until it is retried or removed.
    public var blocksSend: Bool { !isReady }

    /// Why the chip failed, for its error line; nil otherwise.
    public var failureMessage: String? {
        if case .failed(let message) = state { return message }
        return nil
    }
}

/// Whether the composer may send: text that is not blank, or at
/// least one ready attachment, and no chip still preparing,
/// uploading or failed. The session's `canSendDraft` and the tests
/// share this one rule; the composer's own rule mirrors it.
func composerDraftCanSend(
    text: String, attachments: [PendingAttachment], editing: Bool = false
) -> Bool {
    // An edit carries no new files: chips present while editing
    // hold Send back until they are removed or the edit is cancelled.
    if editing {
        return attachments.isEmpty
            && !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }
    guard attachments.allSatisfy(\.isReady) else { return false }
    if attachments.contains(where: \.isReady) { return true }
    return !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
}

/// The upload ids any journal entry still claims, lowercased as
/// maxd stores them: a queued or review post's attachments and the
/// reviewed post the composer holds. Clearing or handing over
/// chips must never delete these uploads, or the journal entry
/// could never be resent; only the owner's explicit chip removal
/// deletes one.
func journalReferencedAttachmentIDs(
    posts: [PendingChatSend], retryPost: PendingChatSend?
) -> Set<String> {
    var ids: Set<String> = []
    for post in posts + [retryPost].compactMap({ $0 }) {
        for attachment in post.attachments ?? [] {
            ids.insert(attachment.id.lowercased())
        }
    }
    return ids
}

/// The chips whose stored upload a clear, mismatch or handover
/// drop deletes: ready, uploading or failed (a failed upload may
/// have landed; maxd answers 409 for one it still claims and the
/// delete is best effort), except journal-referenced uploads and
/// chips the receiving session already holds under the same id.
func attachmentIDsToDelete(
    chips: [PendingAttachment], journalReferenced: Set<String>,
    alreadyHeld: Set<UUID> = []
) -> [UUID] {
    chips.filter { chip in
        (chip.isReady || chip.isUploading || chip.failureMessage != nil)
            && !journalReferenced.contains(chip.engineID)
            && !alreadyHeld.contains(chip.id)
    }.map(\.id)
}

/// Whether the chips together exceed the per-message byte limit.
func attachmentTotalExceeds(_ chips: [PendingAttachment], limitBytes: Int) -> Bool {
    chips.reduce(0) { $0 + $1.byteSize } > limitBytes
}

/// The work behind one chip, kept out of the chip's Equatable state:
/// the picked bytes until preparation succeeds, the prepared bytes
/// from then on, so a retry never re-reads or re-encodes. A chip
/// restored from the journal has neither: maxd already holds its
/// bytes, and only removal (a DELETE) or the send touches it.
struct AttachmentWork: Equatable, Sendable {
    var picked: PickedAttachment?
    var prepared: PreparedAttachment?
}

/// The attachment limits preparation and the chip count enforce, as
/// the engine publishes them in `attachment_limits`. The fallback is
/// the design's table, for the moments before a version answer or
/// from an engine that lists the feature without the limits: the
/// engine checks again and is the authority either way.
struct AttachmentPreparationLimits: Equatable, Sendable {
    var maxPerMessage: Int
    var maxMessageBytes: Int
    var maxUploadBytes: Int
    var imageMaxEdgePx: Int
    var imageMaxBytes: Int
    var pdfMaxBytes: Int
    var textMaxBytes: Int
    var textSuffixes: [String]

    static let fallback = AttachmentPreparationLimits(
        maxPerMessage: 5,
        maxMessageBytes: 20 * 1024 * 1024,
        maxUploadBytes: 20 * 1024 * 1024,
        imageMaxEdgePx: 2048,
        imageMaxBytes: 5 * 1024 * 1024,
        pdfMaxBytes: 20 * 1024 * 1024,
        textMaxBytes: 5 * 1024 * 1024,
        textSuffixes: [".txt", ".md", ".markdown", ".csv", ".json"]
    )

    init(
        maxPerMessage: Int, maxMessageBytes: Int, maxUploadBytes: Int,
        imageMaxEdgePx: Int, imageMaxBytes: Int, pdfMaxBytes: Int,
        textMaxBytes: Int, textSuffixes: [String]
    ) {
        self.maxPerMessage = maxPerMessage
        self.maxMessageBytes = maxMessageBytes
        self.maxUploadBytes = maxUploadBytes
        self.imageMaxEdgePx = imageMaxEdgePx
        self.imageMaxBytes = imageMaxBytes
        self.pdfMaxBytes = pdfMaxBytes
        self.textMaxBytes = textMaxBytes
        self.textSuffixes = textSuffixes
    }

    init(_ limits: AttachmentLimitsOut?) {
        guard let limits else {
            self = .fallback
            return
        }
        self.init(
            maxPerMessage: limits.maxPerMessage,
            maxMessageBytes: limits.maxMessageBytes,
            maxUploadBytes: limits.maxUploadBytes,
            imageMaxEdgePx: limits.imageMaxEdgePx,
            imageMaxBytes: limits.imageMaxBytes,
            pdfMaxBytes: limits.pdfMaxBytes,
            textMaxBytes: limits.textMaxBytes,
            textSuffixes: limits.textSuffixes
        )
    }
}

/// The kind a picked name suggests, for a chip that never reaches
/// preparation (over the count limit). Preparation decides the real
/// kind from the bytes, as the engine does.
func attachmentKindHint(name: String, limits: AttachmentPreparationLimits) -> AttachmentKind {
    let suffix = "." + (name as NSString).pathExtension.lowercased()
    if suffix == ".pdf" { return .pdf }
    if limits.textSuffixes.contains(suffix) { return .text }
    if [".jpg", ".jpeg", ".png", ".heic", ".heif", ".gif", ".webp", ".tiff"].contains(suffix) {
        return .image
    }
    return .unknown("")
}

extension PendingChatAttachment {
    /// The journal's copy of a ready chip: everything the post and
    /// the optimistic bubble need once the chip itself is gone.
    init(_ chip: PendingAttachment) {
        self.init(
            id: chip.engineID, name: chip.name, kind: chip.kind.rawValue,
            byteSize: chip.byteSize, width: chip.width, height: chip.height
        )
    }
}

extension ChatAttachment {
    /// The optimistic bubble's copy of a ready chip.
    init(_ chip: PendingAttachment) {
        self.init(
            id: chip.engineID, kind: chip.kind, name: chip.name,
            byteSize: chip.byteSize, width: chip.width, height: chip.height
        )
    }

    /// The bubble's copy of a journal entry's attachment, when the
    /// pending bubble is restored after a relaunch.
    init(_ journal: PendingChatAttachment) {
        self.init(
            id: journal.id, kind: AttachmentKind(rawValue: journal.kind),
            name: journal.name, byteSize: journal.byteSize,
            width: journal.width, height: journal.height
        )
    }
}

extension PendingAttachment {
    /// A chip restored from a journal entry under review: maxd holds
    /// the bytes already, so it comes back ready under its own id.
    init(_ journal: PendingChatAttachment) {
        self.init(
            id: UUID(uuidString: journal.id) ?? UUID(), name: journal.name,
            kind: AttachmentKind(rawValue: journal.kind),
            byteSize: journal.byteSize, state: .ready
        )
        width = journal.width
        height = journal.height
    }
}

/// Why an upload failed, in the chip's words: maxd's 413 names the
/// size limit; a full or rate-limited engine (507, 429) and every
/// other failure keep the generic line, whose Try again is the
/// remedy either way.
func attachmentUploadFailureText(
    _ error: any Error, limits: AttachmentPreparationLimits
) -> String {
    if case .http(413, _) = error as? MaxClientError {
        return AttachmentPreparationFailure
            .tooLarge(limitBytes: limits.maxUploadBytes).ownerText
    }
    return attachmentFailureText()
}

extension ChatSession {
    /// A send claiming attachments on an engine that no longer
    /// lists them is held for review, never posted without its
    /// files; the reviewed resend restores its chips. Called by
    /// the queue's flush beside the slash hold.
    func holdUnsupportedAttachmentPosts() {
        // Slash never carries attachments: an entry claiming both
        // is held for review, not routed nowhere forever.
        let slashWithAttachments = posts.filter {
            $0.hasAttachments && $0.slash != nil && $0.phase != .review
                && !isRecovered($0, held: heldRecoveredIDs)
        }
        for post in slashWithAttachments {
            deferPendingForReview(post, skillIssue: .unavailable)
        }
        guard engineHasAttachments == false else { return }
        let unsupported = posts.filter {
            $0.hasAttachments && $0.phase != .review
                && !isRecovered($0, held: heldRecoveredIDs)
        }
        for post in unsupported { deferPendingForReview(post) }
    }

}
