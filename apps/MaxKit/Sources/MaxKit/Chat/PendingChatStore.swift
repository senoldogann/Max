import Foundation

struct PendingChatSend: Codable, Equatable, Sendable {
    enum Phase: String, Codable, Sendable {
        case waiting
        case postedWithID
        case review

        func mayPost(queueSupported: Bool) -> Bool {
            switch self {
            case .waiting: true
            case .postedWithID: queueSupported
            case .review: false
            }
        }
    }

    let id: UUID
    let conversationID: String
    let text: String
    let date: Date
    /// The language a spoken send reads its reply aloud in. Only a send
    /// made in this session carries it: loading the journal drops it
    /// (task 888), so it is a var the store clears.
    var spokenLanguage: String?
    let dictated: Bool
    var phase: Phase = .waiting
    /// Set on an entry of a chat deleted on another device whose text went
    /// back to the composer: the entry stays only so the text survives
    /// until the owner sends it or empties the composer. Such an entry is
    /// written as `.review`, so a build that predates this key, which
    /// ignores it, never posts the entry either; a journal written before
    /// it decodes as nil.
    var recoveredFromDeletedChat: Bool?

    var slash: PendingSlashSend?
    var skillIssue: SkillDraftIssue?
    /// The uploaded attachments this send claims, in chip order;
    /// nil for a plain text send and in a journal written before
    /// attachments. The bytes are already on maxd under these ids;
    /// the journal keeps only what the post and the bubble need.
    var attachments: [PendingChatAttachment]?
    /// The card this message replies to, sent as `reply_to`; a journal
    /// written before replies decodes as nil.
    var replyTarget: ChatReplyTarget? = nil
    /// Where the message came from, sent as `source` (task 698); a
    /// journal written before sources decodes as nil and the send
    /// derives it from `dictated`.
    var source: MessageSource? = nil

    /// The source this entry declares: its own, or the one its
    /// dictated flag implies for a journal that predates the field.
    var declaredSource: MessageSource {
        source ?? (dictated ? .dictation : .composer)
    }

    /// The approximate location captured when the owner sent this
    /// (task 460), so a queued send attaches where it was written, not
    /// where the queue drains. A journal written before it decodes nil.
    var location: TurnLocation? = nil

    func repeats(
        conversationID: String, text: String, slash: PendingSlashSend?, replyTo: ReplyToIn? = nil,
        attachments: [PendingChatAttachment]? = nil, source: MessageSource? = nil
    ) -> Bool {
        // The engine answers 409 for the same message id with another
        // target or another source.
        guard self.conversationID == conversationID, self.slash == slash,
              replyTarget?.reply == replyTo, self.attachments == attachments,
              source == nil || declaredSource == source else { return false }
        // The engine compares the pinned ID, revision and transmitted words;
        // editor whitespace around those words is not part of the request.
        if case .skill? = slash { return true }
        return self.text == text
    }

    /// Whether the entry holds recovered text: never posted, never shown.
    var isRecovered: Bool {
        phase == .review && recoveredFromDeletedChat == true
    }

    /// Whether the entry claims uploaded attachments: it posts
    /// through the attachment route, never the queued or legacy one.
    var hasAttachments: Bool {
        attachments?.isEmpty == false
    }
}

/// One uploaded attachment a journal entry claims. The kind is the
/// engine's raw word, so a kind this build does not know round-trips
/// unchanged; the id is the lowercase uuid maxd stored it under.
struct PendingChatAttachment: Codable, Equatable, Sendable {
    let id: String
    let name: String
    let kind: String
    let byteSize: Int
    let width: Int?
    let height: Int?
}

/// Moves the messages waiting under this endpoint's legacy journal scope
/// into the current one. The legacy scope also hashed the device token, so
/// it is computed from the token in hand: only this endpoint's journal ever
/// moves, never one kept for another Mac. A missing legacy folder is the
/// usual case and moves nothing; the folder is removed once it is empty.
func migrateLegacyPendingChatScope(root: URL, legacyScope: String, currentScope: String) throws {
    let manager = FileManager.default
    let legacy = root.appendingPathComponent(legacyScope, isDirectory: true)
    guard legacyScope != currentScope, manager.fileExists(atPath: legacy.path) else { return }
    let current = root.appendingPathComponent(currentScope, isDirectory: true)
    let files = try manager.contentsOfDirectory(at: legacy, includingPropertiesForKeys: nil)
    for file in files where UUID(uuidString: file.deletingPathExtension().lastPathComponent) != nil {
        try manager.createDirectory(
            at: current, withIntermediateDirectories: true,
            attributes: [.posixPermissions: 0o700]
        )
        try manager.moveItem(at: file, to: current.appendingPathComponent(file.lastPathComponent))
    }
    if try manager.contentsOfDirectory(at: legacy, includingPropertiesForKeys: nil).isEmpty {
        try manager.removeItem(at: legacy)
    }
}

/// Private per-message journal, separate from evictable chat history.
/// Only a successful engine acknowledgement deletes a submitted message.
struct PendingChatStore: Sendable {
    let directory: URL

    func load() throws -> [PendingChatSend] {
        let files: [URL]
        do {
            files = try FileManager.default.contentsOfDirectory(
                at: directory, includingPropertiesForKeys: nil
            )
        } catch let error as CocoaError where error.code == .fileReadNoSuchFile || error.code == .fileNoSuchFile {
            return []
        }
        let decoder = JSONDecoder()
        return try files.compactMap { file in
            let name = file.deletingPathExtension().lastPathComponent
            let typed = name.hasPrefix("slash-")
            let idText = typed ? String(name.dropFirst("slash-".count)) : name
            guard let id = UUID(uuidString: idText) else { return nil }
            var post = try decoder.decode(PendingChatSend.self, from: Data(contentsOf: file))
            guard post.id == id, (post.slash != nil || post.hasAttachments) == typed else {
                throw CocoaError(.fileReadCorruptFile)
            }
            // A composer send never reads its reply aloud, dictated or
            // typed (task 880), and no explicit voice path journals its
            // send: the voice call and a reply's Read aloud speak without
            // a journal entry. So a loaded entry carrying a spoken
            // language was written by an older build's composer, and
            // accepting it must stay silent (task 888).
            post.spokenLanguage = nil
            return post
        }
            .sorted { ($0.date, $0.id.uuidString) < ($1.date, $1.id.uuidString) }
    }

    func save(_ post: PendingChatSend) throws {
        try FileManager.default.createDirectory(
            at: directory, withIntermediateDirectories: true,
            attributes: [.posixPermissions: 0o700]
        )
        let data = try JSONEncoder().encode(post)
        var file = url(for: post.id, typed: post.slash != nil || post.hasAttachments)
        #if os(iOS)
            try data.write(to: file, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
        #else
            try data.write(to: file, options: .atomic)
        #endif
        try? FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: file.path)
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try? file.setResourceValues(values)
    }

    func acknowledge(_ id: UUID) throws {
        for typed in [false, true] {
            do {
                try FileManager.default.removeItem(at: url(for: id, typed: typed))
            } catch let error as CocoaError where error.code == .fileNoSuchFile {
                continue
            }
        }
    }

    private func url(for id: UUID, typed: Bool) -> URL {
        // Old apps only read bare UUID names. They must never decode a typed
        // request, or a send claiming attachments, as legacy text even if
        // they ignore its new JSON keys: the file would go without its files.
        let name = (typed ? "slash-" : "") + id.uuidString
        return directory.appendingPathComponent(name).appendingPathExtension("json")
    }
}
