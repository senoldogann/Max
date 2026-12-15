import Foundation
import Observation

/// One Identity, Soul or Memory document: loading it, editing a draft, and saving
/// the draft back through `MaxClient`.
///
/// Shared by the Mac inspector and the iOS profile segment, so both save
/// the same way: a conflict (409) keeps the draft and offers a reload,
/// an oversized file (413) and an empty IDENTITY.md or SOUL.md (422) name their cause,
/// and any other failure keeps the draft with a plain message.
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

    private let client: MaxClient

    public init(file: MemoryDocumentFile, client: MaxClient) {
        self.file = file
        self.client = client
    }

    public nonisolated var id: MemoryDocumentFile { file }

    /// Starts editing from the loaded document.
    public func beginEdit() {
        guard let document else { return }
        draft = document.content
        issue = nil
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

    /// Loads the document, replacing any draft. A failure keeps what is
    /// already shown and says why in the owner's words (the Mac not
    /// answering, this device offline); a draft caught in a conflict is
    /// named as kept. Editing that begins or changes while the load is
    /// in flight is newer than the load: its answer is dropped and the
    /// draft is kept (task 434).
    public func load() async {
        guard !working else { return }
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
