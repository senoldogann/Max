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
    let spokenLanguage: String?
    let dictated: Bool
    var phase: Phase = .waiting
    /// Set on an entry of a chat deleted on another device whose text went
    /// back to the composer: the entry stays only so the text survives
    /// until the owner sends it or empties the composer. Such an entry is
    /// written as `.review`, so a build that predates this key, which
    /// ignores it, never posts the entry either; a journal written before
    /// it decodes as nil.
    var recoveredFromDeletedChat: Bool?

    /// Whether the entry holds recovered text: never posted, never shown.
    var isRecovered: Bool {
        phase == .review && recoveredFromDeletedChat == true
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
        return try files.filter { UUID(uuidString: $0.deletingPathExtension().lastPathComponent) != nil }
            .map { try decoder.decode(PendingChatSend.self, from: Data(contentsOf: $0)) }
            .sorted { ($0.date, $0.id.uuidString) < ($1.date, $1.id.uuidString) }
    }

    func save(_ post: PendingChatSend) throws {
        try FileManager.default.createDirectory(
            at: directory, withIntermediateDirectories: true,
            attributes: [.posixPermissions: 0o700]
        )
        let data = try JSONEncoder().encode(post)
        var file = url(for: post.id)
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
        do {
            try FileManager.default.removeItem(at: url(for: id))
        } catch let error as CocoaError where error.code == .fileNoSuchFile {
            return
        }
    }

    private func url(for id: UUID) -> URL {
        directory.appendingPathComponent(id.uuidString).appendingPathExtension("json")
    }
}
