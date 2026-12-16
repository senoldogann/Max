import Foundation
import Observation
import os

/// One Identity, Soul or Memory document: loading it, editing a draft, and saving
/// the draft back through `MaxClient`.
///
/// Shared by the Mac inspector and the iOS profile segment, so both save
/// the same way: a conflict (409) keeps the draft and offers a reload,
/// an oversized file (413) and an empty IDENTITY.md or SOUL.md (422) name their cause,
/// and any other failure keeps the draft with a plain message.
private let memoryLoadLogger = Logger(subsystem: "dev.senoldogan.max", category: "MemoryLoad")

/// Logs how long a card tap took to put the viewer on screen, so the
/// open time is measured on the owner's Mac and phone, not guessed
/// (task 853). A nil tap (a push opened the viewer) logs nothing.
@MainActor
public func logMemoryViewerOpen(file: MemoryDocumentFile, tappedAt: Date?) {
    guard let tappedAt else { return }
    memoryLoadLogger.info(
        "viewer \(file.rawValue, privacy: .public) open in \(Int(Date().timeIntervalSince(tappedAt) * 1000), privacy: .public) ms"
    )
}

@MainActor
@Observable
public final class MemoryDocumentSession: Identifiable {
    public let file: MemoryDocumentFile
    /// The document as last loaded or saved, or nil before the first load.
    public private(set) var document: MemoryDocument?
    /// The edit in progress. The editor binds to this directly.
    public var draft = ""
    public private(set) var editing = false
    public private(set) var working = false
    /// True after a save met a newer version on the server. Saving stays
    /// blocked until the draft is discarded and the file reloaded.
    public private(set) var conflict = false
    /// Why the last load or save failed, or nil.
    public private(set) var issue: String?
    /// True when the engine does not serve this document yet: an older
    /// engine without IDENTITY.md, discovered from `GET /v1/version`
    /// before the document is ever asked for (task 540).
    public private(set) var unsupported = false

    private var client: MaxClient

    public init(file: MemoryDocumentFile, client: MaxClient) {
        self.file = file
        self.client = client
    }

    public nonisolated var id: MemoryDocumentFile { file }

    /// Points the session at a reconnected client, keeping the loaded
    /// document, the draft and a conflict exactly as they are: the
    /// roots own the session through an offline spell (task 728), and
    /// the save after the reconnect goes to the new client against the
    /// same base hash, so a file changed meanwhile still meets a 409.
    public func adopt(client: MaxClient) {
        self.client = client
    }

    /// Starts editing from the loaded document. Editing already in
    /// progress resumes its draft instead of starting over: the editor
    /// sheet can be taken away by an offline switch or a panel change
    /// while the session, and its draft, stay with the root (task 728).
    public func beginEdit() {
        guard let document else { return }
        if !editing {
            draft = document.content
            issue = nil
        }
        editing = true
    }

    /// Drops the draft. A conflict's message stays, because the loaded
    /// document is still older than the server's.
    public func cancel() {
        editing = false
        draft = ""
        if !conflict {
            issue = nil
        }
    }

    /// Loads the document. A draft being edited is kept and the load
    /// does not run, unless the owner asked to discard the draft and
    /// reload (the conflict notice): a segment or viewer reappearing
    /// after an offline spell must not wipe unsaved edits (task 728).
    /// A failure keeps what is already shown and says why in the
    /// owner's words (the Mac not
    /// answering, this device offline); a draft caught in a conflict is
    /// named as kept. Editing that begins or changes while the load is
    /// in flight is newer than the load: its answer is dropped and the
    /// draft is kept (task 434).
    public func load(discardingDraft: Bool = false) async {
        guard !working, discardingDraft || !editing else { return }
        let loadStarted = Date()
        working = true
        defer { working = false }
        let editingAtStart = editing
        let draftAtStart = draft
        do {
            // Only a version answer that lacks IDENTITY.md means the engine is too old;
            // a failed check is a real error and shows as one (review-423).
            unsupported = false
            if file == .identity {
                let info = try await client.serverInfo()
                guard info.identityFile == true else {
                    unsupported = true
                    issue = String(
                        localized: "Update Max on your Mac to edit Identity.", table: "Memory", bundle: .module
                    )
                    return
                }
            }
            let loaded = try await client.readMemory(file: file)
            guard !Task.isCancelled, editing == editingAtStart, draft == draftAtStart
            else { return }
            document = loaded
            memoryLoadLogger.info(
                "loaded \(self.file.rawValue, privacy: .public) in \(Int(Date().timeIntervalSince(loadStarted) * 1000), privacy: .public) ms, \(loaded.content.count, privacy: .public) chars"
            )
            draft = ""
            editing = false
            conflict = false
            issue = nil
        } catch {
            if !Task.isCancelled, editing == editingAtStart, draft == draftAtStart {
                issue = conflict && editing
                    ? String(localized: "Couldn’t load the new version. Your draft is still here.", table: "Memory", bundle: .module)
                    : ownerFacingErrorText(for: error)
            }
        }
    }

    /// Saves the draft against the loaded document's hash. Typing
    /// while the save is in flight is newer than the save: the saved
    /// document lands, and the newer draft stays open on top of it
    /// instead of being wiped (task 434). Returns how it ended, so a
    /// rename can word it and retry a conflict (review-423).
    @discardableResult
    public func save() async -> MemorySaveOutcome {
        guard !working, !conflict, let document else { return .notSent }
        working = true
        defer { working = false }
        let savedDraft = draft
        do {
            self.document = try await client.writeMemory(
                file: file, content: savedDraft, baseSHA256: document.sha256
            )
            if draft == savedDraft {
                draft = ""
                editing = false
            }
            issue = nil
            return .saved
        } catch {
            let outcome = memorySaveOutcome(for: error)
            if outcome == .conflict {
                conflict = true
            }
            issue = memorySaveIssue(outcome, file: file)
            return outcome
        }
    }

    /// Whether the rename pencil is enabled (see `identityRenameEnabled`).
    public var renameEnabled: Bool {
        identityRenameEnabled(
            hasDocument: document != nil, working: working, editing: editing,
            conflict: conflict, unsupported: unsupported
        )
    }

    /// Writes `name` into IDENTITY.md's Name line, the iPhone's and the
    /// Mac's rename (review-423). A conflict reloads the file once and
    /// writes the name into the fresh text, so a change Max or the other
    /// device made meanwhile is kept. A rename that does not land keeps
    /// the loaded document and says why in `issue`; a conflict that is
    /// still there leaves `conflict` set until a reload clears it.
    @discardableResult
    public func rename(to name: String) async -> MemorySaveOutcome {
        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard file == .identity, !trimmed.isEmpty, renameEnabled else { return .notSent }
        var retried = false
        while true {
            guard let document else { return .notSent }
            draft = withIdentityName(content: document.content, name: trimmed)
            let outcome = await save()
            switch identityRenameStep(after: outcome, retried: retried) {
            case .finish:
                if outcome != .saved {
                    draft = ""
                }
                if let notice = identityRenameNotice(outcome) {
                    issue = notice
                }
                return outcome
            case .reloadAndRetry:
                retried = true
                draft = ""
                await load()
                if conflict {
                    issue = identityRenameNotice(.conflict)
                    return .conflict
                }
            }
        }
    }
}

/// The Soul and Memory sessions together, owned by a root that stays
/// while the segment or inspector showing them is removed: the iOS
/// profile sheet and the Mac root (task 728). An offline spell keeps
/// the pair, so a draft survives it; the reconnect adopts its client
/// into both sessions instead of building new ones.
@MainActor
public final class MemoryDocumentsSession {
    public let soul: MemoryDocumentSession
    public let memory: MemoryDocumentSession

    public init(client: MaxClient) {
        soul = MemoryDocumentSession(file: .soul, client: client)
        memory = MemoryDocumentSession(file: .memory, client: client)
    }

    /// Points both sessions at a reconnected client, drafts kept.
    public func adopt(client: MaxClient) {
        soul.adopt(client: client)
        memory.adopt(client: client)
    }
}
