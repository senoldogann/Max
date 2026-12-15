import Foundation

/// One file the owner picked for the composer, as the pickers hand it
/// over: the name it keeps and the bytes as read. Preparation
/// (`AttachmentPreparation.swift`) decides what is actually uploaded.
///
/// A video travels by `sourceURL` instead (task 574 patch B): a clip
/// may be 200 MiB, so its bytes never load into memory and `data`
/// stays empty. The URL must stay readable until the chip is ready
/// or removed (a retry re-reads it). A source inside the temporary
/// directory is an owned copy the session deletes with the chip;
/// a source anywhere else is the owner's file and is never deleted.
/// A security-scoped URL is re-opened around each read.
public struct PickedAttachment: Equatable, Sendable {
    public let name: String
    public let data: Data
    public let sourceURL: URL?

    public init(name: String, data: Data, sourceURL: URL? = nil) {
        self.name = name
        self.data = data
        self.sourceURL = sourceURL
    }

    /// The picked size the chip shows while preparing: the bytes in
    /// hand, or the source file's size when it travels by URL.
    public var byteSize: Int {
        guard let sourceURL else { return data.count }
        let scoped = sourceURL.startAccessingSecurityScopedResource()
        defer {
            if scoped { sourceURL.stopAccessingSecurityScopedResource() }
        }
        let size = try? sourceURL.resourceValues(forKeys: [.fileSizeKey]).fileSize
        return size ?? data.count
    }
}

/// One attachment chip in the composer, from pick to send
/// (docs/composer-attachments.md): it prepares, uploads with real
/// progress, and is ready once maxd holds the bytes. A failed chip
/// keeps its place and its bytes, so Try again re-sends the same id.
/// The id is the upload id the client chose; `engineID` is the
/// lowercase form maxd stores and the journal carries.
public struct PendingAttachment: Identifiable, Equatable, Sendable {
    public enum State: Equatable, Sendable {
        case preparing
        case uploading(progress: Double)
        case ready
        case failed(message: String)
    }

    public let id: UUID
    /// The name the chip shows; preparation may change it.
    public internal(set) var name: String
    public internal(set) var kind: AttachmentKind
    /// The size the chip shows.
    public internal(set) var byteSize: Int
    public internal(set) var state: State
    /// A small JPEG for the chip's thumbnail; nil for a file chip.
    var previewData: Data?
    /// The prepared pixel size, for the bubble's aspect.
    var width: Int?
    var height: Int?

    /// Equality ignores `previewData`: a thumbnail is not a new chip.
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

    /// The chip holds Send back until maxd holds its file.
    public var blocksSend: Bool { !isReady }

    /// Why the chip failed, for its error line; nil otherwise.
    public var failureMessage: String? {
        if case .failed(let message) = state { return message }
        return nil
    }
}

/// Whether the composer may send: text that is not blank, or at
/// least one ready attachment, and no chip still blocking. The
/// session's `canSendDraft` and the tests share this one rule.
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
/// maxd stores them. Clearing or handing over chips must never
/// delete these uploads; only explicit chip removal deletes one.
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

/// The chips whose stored upload a clear or handover drop deletes:
/// ready, uploading or failed, except journal-referenced uploads
/// and chips the receiving session already holds.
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

/// The per-message byte total the items pass, or nil when they fit:
/// videos total apart against the video ceiling and every other
/// kind against the message total, as the engine totals them, so a
/// 200 MiB clip rides beside the files a run reads. The limit
/// returned is the one the chip names.
func attachmentTotalLimitExceeded(
    _ items: [(kind: AttachmentKind, byteSize: Int)],
    limits: AttachmentPreparationLimits
) -> Int? {
    let videoBytes = items.filter { $0.kind == .video }.reduce(0) { $0 + $1.byteSize }
    if videoBytes > limits.videoMaxBytes { return limits.videoMaxBytes }
    let otherBytes = items.filter { $0.kind != .video }.reduce(0) { $0 + $1.byteSize }
    if otherBytes > limits.maxMessageBytes { return limits.maxMessageBytes }
    return nil
}

/// The work behind one chip, kept out of the chip's Equatable state:
/// the picked bytes until preparation succeeds, the prepared bytes
/// from then on, so a retry never re-reads or re-encodes. A video's
/// prepared form is a temp file the session keeps for the retry and
/// deletes once maxd holds the bytes or the chip leaves; its picked
/// URL stays beside it, so a purged temp file can prepare again. A
/// journal-restored chip has neither: maxd holds its bytes already.
struct AttachmentWork: Equatable, Sendable {
    var picked: PickedAttachment?
    var prepared: PreparedAttachment?
}

/// Deletes one chip's temp files: the prepared video, and the
/// picked source when it is an owned copy in the temporary
/// directory. Every path that drops a chip's work goes through
/// here, so neither file outlives its chip; a source outside the
/// temporary directory is the owner's file and stays.
func discardAttachmentWorkFiles(_ work: AttachmentWork?) {
    if let url = work?.prepared?.fileURL {
        try? FileManager.default.removeItem(at: url)
    }
    if let source = work?.picked?.sourceURL, isOwnedTempFile(source) {
        try? FileManager.default.removeItem(at: source)
    }
}

/// Whether a picked source is a copy this app owns: inside the
/// temporary directory under the pickers' own name prefix. The
/// temporary directory is shared (the Mac app is not sandboxed),
/// so a file merely living there may be the owner's original.
func isOwnedTempFile(_ url: URL) -> Bool {
    let temp = FileManager.default.temporaryDirectory.standardizedFileURL.path
    let path = url.standardizedFileURL.path
    return path.hasPrefix(temp + "/")
        && url.lastPathComponent.hasPrefix("max-picked-video-")
}

/// The attachment limits preparation and the chip count enforce, as
/// the engine publishes them in `attachment_limits`, with the
/// design's table as fallback before a version answer. The engine
/// checks again and is the authority either way.
struct AttachmentPreparationLimits: Equatable, Sendable {
    var maxPerMessage: Int
    var maxMessageBytes: Int
    var maxUploadBytes: Int
    var imageMaxEdgePx: Int
    var imageMaxBytes: Int
    var pdfMaxBytes: Int
    var textMaxBytes: Int
    var textSuffixes: [String]
    var videoMaxBytes: Int
    var videoMediaTypes: [String]

    /// A video's ceiling before any version answer, when the limits
    /// are entirely absent: 200 MiB of MP4 or QuickTime. Limits that
    /// arrive without video fields mean an engine with no video at
    /// all (see `init(_:)`), never this fallback.
    static let fallbackVideoMaxBytes = 200 * 1024 * 1024
    static let fallbackVideoMediaTypes = ["video/mp4", "video/quicktime"]

    static let fallback = AttachmentPreparationLimits(
        maxPerMessage: 5,
        maxMessageBytes: 20 * 1024 * 1024,
        maxUploadBytes: 20 * 1024 * 1024,
        imageMaxEdgePx: 2048,
        imageMaxBytes: 5 * 1024 * 1024,
        pdfMaxBytes: 20 * 1024 * 1024,
        textMaxBytes: 5 * 1024 * 1024,
        textSuffixes: [".txt", ".md", ".markdown", ".csv", ".json"],
        videoMaxBytes: fallbackVideoMaxBytes,
        videoMediaTypes: fallbackVideoMediaTypes
    )

    init(
        maxPerMessage: Int, maxMessageBytes: Int, maxUploadBytes: Int,
        imageMaxEdgePx: Int, imageMaxBytes: Int, pdfMaxBytes: Int,
        textMaxBytes: Int, textSuffixes: [String],
        videoMaxBytes: Int = AttachmentPreparationLimits.fallbackVideoMaxBytes,
        videoMediaTypes: [String] = AttachmentPreparationLimits.fallbackVideoMediaTypes
    ) {
        self.maxPerMessage = maxPerMessage
        self.maxMessageBytes = maxMessageBytes
        self.maxUploadBytes = maxUploadBytes
        self.imageMaxEdgePx = imageMaxEdgePx
        self.imageMaxBytes = imageMaxBytes
        self.pdfMaxBytes = pdfMaxBytes
        self.textMaxBytes = textMaxBytes
        self.textSuffixes = textSuffixes
        self.videoMaxBytes = videoMaxBytes
        self.videoMediaTypes = videoMediaTypes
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
            textSuffixes: limits.textSuffixes,
            // Limits present but video fields absent: that engine
            // predates video and takes none, so no ceiling and no
            // media types — the fallback is only for limits that
            // have not arrived at all (task 574 patch B review).
            videoMaxBytes: limits.videoMaxBytes ?? 0,
            videoMediaTypes: limits.videoMediaTypes ?? []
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
    if videoContentType(name: name) != nil { return .video }
    return .unknown("")
}

extension PendingChatAttachment {
    /// The journal's copy of a ready chip.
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

    /// The bubble's copy of a journal entry's attachment.
    init(_ journal: PendingChatAttachment) {
        self.init(
            id: journal.id, kind: AttachmentKind(rawValue: journal.kind),
            name: journal.name, byteSize: journal.byteSize,
            width: journal.width, height: journal.height
        )
    }
}

extension PendingAttachment {
    /// A chip restored from a journal entry: ready under its own id.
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
/// size limit; every other failure keeps the generic line.
func attachmentUploadFailureText(
    _ error: any Error, limits: AttachmentPreparationLimits,
    kind: AttachmentKind = .unknown("")
) -> String {
    if case .http(413, _) = error as? MaxClientError {
        // The kind's own ceiling: the upload ceiling is the video
        // one now, so it would name the wrong limit for a file.
        let limit = switch kind {
        case .video: limits.videoMaxBytes
        case .image: limits.imageMaxBytes
        case .pdf: limits.pdfMaxBytes
        case .text: limits.textMaxBytes
        default: limits.maxUploadBytes
        }
        return AttachmentPreparationFailure.tooLarge(limitBytes: limit).ownerText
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

/// The chip's generic failure; the bytes stay for Try again.
func attachmentFailureText() -> String {
    String(localized: "Could not attach the file. Try again.", table: "Chat", bundle: .module)
}

/// The failed chip over the count limit names the limit.
func attachmentCountLimitText(_ limit: Int) -> String {
    String(localized: "You can attach up to \(limit) files.", table: "Chat", bundle: .module)
}

/// Why a slash-leading draft with chips did not send.
func attachmentsWithSkillText() -> String {
    String(localized: "Attachments cannot be sent with a skill command.", table: "Chat", bundle: .module)
}
