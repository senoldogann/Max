import Foundation
import Observation

/// One Soul or Memory document: loading it, editing a draft, and saving
/// the draft back through `MaxClient`.
///
/// Shared by the Mac inspector and the iOS profile segment, so both save
/// the same way: a conflict (409) keeps the draft and offers a reload,
/// an oversized file (413) and an empty SOUL.md (422) name their cause,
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
        working = true
        defer { working = false }
        let editingAtStart = editing
        let draftAtStart = draft
        do {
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
    /// instead of being wiped (task 434).
    public func save() async {
        guard !working, !conflict, let document else { return }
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
        } catch MaxClientError.http(let status, _) {
            switch status {
            case 409:
                conflict = true
                issue = String(localized: "Max changed this file while you were editing.", table: "Memory", bundle: .module)
            case 413:
                issue = String(localized: "This file is over 64 KB. Shorten it before saving.", table: "Memory", bundle: .module)
            case 422 where file == .soul:
                issue = String(localized: "Soul can’t be empty.", table: "Memory", bundle: .module)
            default:
                issue = String(localized: "Couldn’t save. Your draft is still here.", table: "Memory", bundle: .module)
            }
        } catch {
            issue = String(localized: "Couldn’t save. Your draft is still here.", table: "Memory", bundle: .module)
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
