import Foundation

/// Where a shared message goes: a new chat or the current chat.
public enum ShareTarget: String, Codable, Equatable, Sendable, CaseIterable {
    case newChat
    case currentChat
}

/// One file a share carries, kept beside its payload in the inbox.
public struct SharedFile: Codable, Equatable, Sendable {
    public var name: String
    public var contentType: String
    /// The file's name inside the payload's inbox folder.
    public var storedName: String

    public init(name: String, contentType: String, storedName: String) {
        self.name = name
        self.contentType = contentType
        self.storedName = storedName
    }
}

/// What another app shared into Max, kept for the app to send.
public struct SharePayload: Codable, Equatable, Sendable, Identifiable {
    public var id: UUID
    public var createdAt: Date
    public var target: ShareTarget
    /// The owner's words about the share, as typed in the sheet.
    public var note: String
    public var texts: [String]
    public var urls: [String]
    public var files: [SharedFile]

    public init(
        id: UUID = UUID(),
        createdAt: Date = Date(),
        target: ShareTarget,
        note: String,
        texts: [String],
        urls: [String],
        files: [SharedFile]
    ) {
        self.id = id
        self.createdAt = createdAt
        self.target = target
        self.note = note
        self.texts = texts
        self.urls = urls
        self.files = files
    }

    /// Note first, then shared text and links; empty for files only.
    public var messageText: String {
        ([note] + texts + urls)
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }
            .joined(separator: "\n\n")
    }

    /// Whether there is anything to send at all.
    public var isEmpty: Bool { messageText.isEmpty && files.isEmpty }
}

/// One file a share keeps: bytes already in memory, or a file the
/// inbox copies in without reading it (a video, task 444).
public enum ShareKeptFile: Sendable {
    case data(Data)
    case file(URL)
}

/// The App Group inbox both share extensions write and both apps read.
public struct ShareInbox: Sendable {
    /// The App Group both apps and both extensions share.
    public static let appGroup = "group.dev.senoldogan.max"

    /// What the sheet says when a share could not be kept.
    public static var keepFailedMessage: String {
        String(
            localized: "Max could not keep this share. Open Max, then try again.",
            bundle: .module
        )
    }

    public let directory: URL

    public init(directory: URL) {
        self.directory = directory
    }

    /// The App Group inbox, or nil when the capability is not enabled.
    public static func inAppGroup() -> ShareInbox? {
        guard
            let container = FileManager.default.containerURL(
                forSecurityApplicationGroupIdentifier: appGroup
            )
        else { return nil }
        return ShareInbox(directory: container.appending(path: "ShareInbox", directoryHint: .isDirectory))
    }

    /// Keeps a payload and its files (`fileData` parallel to `files`).
    public func keep(_ payload: SharePayload, fileData: [Data]) throws {
        try keep(payload, files: fileData.map(ShareKeptFile.data))
    }

    /// Keeps a payload and its files (`files` parallel to the
    /// payload's files). A file source is copied, never read, so a
    /// video stays out of the extension's memory.
    public func keep(_ payload: SharePayload, files: [ShareKeptFile]) throws {
        let storedNames = payload.files.map(\.storedName)
        guard files.count == payload.files.count,
            Set(storedNames).count == storedNames.count,
            storedNames.allSatisfy(Self.isSafeStoredName)
        else {
            throw CocoaError(.fileWriteUnknown)
        }
        let folder = folder(for: payload.id)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        for (file, kept) in zip(payload.files, files) {
            let destination = folder.appending(path: file.storedName)
            switch kept {
            case .data(let data):
                try data.write(to: destination, options: .atomic)
            case .file(let source):
                try? FileManager.default.removeItem(at: destination)
                try FileManager.default.copyItem(at: source, to: destination)
            }
        }
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .secondsSince1970
        encoder.outputFormatting = [.sortedKeys]
        try encoder.encode(payload).write(
            to: folder.appending(path: "payload.json"), options: .atomic
        )
    }

    /// Kept payloads, oldest first; unfinished writes are skipped.
    public func pending() -> [SharePayload] {
        let folders =
            (try? FileManager.default.contentsOfDirectory(
                at: directory, includingPropertiesForKeys: nil
            )) ?? []
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .secondsSince1970
        return folders.compactMap { folder in
            guard let data = try? Data(contentsOf: folder.appending(path: "payload.json")),
                let payload = try? decoder.decode(SharePayload.self, from: data),
                folder.lastPathComponent == payload.id.uuidString
            else { return nil }
            return payload
        }
        .sorted { $0.createdAt < $1.createdAt }
    }

    /// The bytes of one kept file, for the attachment upload.
    public func data(for file: SharedFile, in payload: SharePayload) throws -> Data {
        try Data(contentsOf: fileURL(for: file, in: payload))
    }

    /// Where one kept file sits, so the drain uploads it from disk
    /// instead of loading it (a video, task 444). A missing file
    /// throws, which the drain reports as blocked.
    public func fileURL(for file: SharedFile, in payload: SharePayload) throws -> URL {
        guard Self.isSafeStoredName(file.storedName) else {
            throw CocoaError(.fileReadInvalidFileName)
        }
        let url = folder(for: payload.id).appending(path: file.storedName)
        guard FileManager.default.fileExists(atPath: url.path) else {
            throw CocoaError(.fileReadNoSuchFile)
        }
        return url
    }

    /// A stored name stays in its folder and never shadows the payload
    /// or its drain state.
    static func isSafeStoredName(_ name: String) -> Bool {
        !name.isEmpty && !name.contains("/") && name != "." && name != ".."
            && name != "payload.json" && name != "drain.json"
    }

    /// Drops a payload and its files, after the app has sent it.
    public func remove(_ payload: SharePayload) {
        try? FileManager.default.removeItem(at: folder(for: payload.id))
    }

    /// Drops every kept share, payload folders and drain state
    /// alike, unfinished writes included: unpairing and the owner
    /// erase clear the inbox, so one pairing's shares never show
    /// to, or send to, the next. The next keep recreates it.
    public func clear() {
        try? FileManager.default.removeItem(at: directory)
    }

    /// Internal: the drain state beside the payload lives here too
    /// (ShareDrainState.swift).
    func folder(for id: UUID) -> URL {
        directory.appending(path: id.uuidString, directoryHint: .isDirectory)
    }
}
