import Foundation
import Observation

/// What a drawer delete ended as. The root keeps its own-delete mark for
/// every outcome but `kept`: a delete that got no answer may have happened
/// on maxd, so a later 404 for that chat is this device's own delete, and
/// its unsent text is dropped instead of recovered into the composer.
public enum SideChatDelete: Equatable, Sendable {
    /// maxd has no such chat any more: a 204, or a 404 for one another
    /// device already deleted.
    case deleted
    /// maxd answered and kept the chat: 409 with a run in flight, or
    /// another answer.
    case kept
    /// No answer came: the delete may or may not have happened on maxd.
    case unknown
}

/// The drawer's conversation list: loads it, searches it through the engine and
/// renames a row. The drawer only draws what this holds.
@MainActor
@Observable
public final class SideChatList {
    public private(set) var rows: [DrawerSideChat] = []
    /// Why the last load or rename failed; the drawer shows it under the list.
    public private(set) var failure: String?

    private let client: MaxClient
    /// Reuse the version answer across search keystrokes, and retry a failed lookup.
    private var engineVersion: VersionOut?
    public var canPin: Bool { engineVersion?.supports(.conversationPinning) == true }
    private var pinningIDs: Set<String> = []
    private var query = ""
    private var openConversationID: String?
    /// The load that waits for the search pause, or the one in flight.
    private var pendingLoad: Task<Void, Never>?
    /// The identity of the newest load. Every fetch takes the next
    /// identity, and a query change takes one too, so an answer for
    /// an older query (or from before a rename's or delete's reload)
    /// is dropped instead of overwriting the current rows, and its
    /// failure is never shown (task 434).
    @ObservationIgnored private var fetchGeneration = 0

    public init(client: MaxClient) {
        self.client = client
    }

    /// Loads the list at once, without the open conversation, with `query` as the
    /// search text. The drawer calls this each time it opens.
    public func load(openConversationID: String?, query: String) async {
        self.openConversationID = openConversationID
        self.query = query
        pendingLoad?.cancel()
        await fetch()
    }

    /// The search field's write. Empty text loads at once; a typed query waits for
    /// the pause, and a new keystroke cancels the wait.
    public func setQuery(_ text: String) {
        query = text
        fetchGeneration += 1
        pendingLoad?.cancel()
        guard sideChatSearchQuery(text) != nil else {
            pendingLoad = Task { await fetch() }
            return
        }
        pendingLoad = Task {
            try? await Task.sleep(for: .milliseconds(SideChatSearch.debounceMilliseconds))
            guard !Task.isCancelled else { return }
            await fetch()
        }
    }

    /// Renames one conversation through `PATCH` and reloads the list. A blank title
    /// is ignored: maxd answers 422 for it.
    public func rename(id: String, title: String) async {
        guard let trimmed = sideChatSearchQuery(title) else { return }
        let generation = fetchGeneration
        do {
            _ = try await client.renameConversation(id: id, title: trimmed)
            if generation == fetchGeneration {
                failure = nil
            }
            await fetch()
        } catch {
            if generation == fetchGeneration {
                failure = ownerFacingErrorText(for: error)
            }
        }
    }

    public func togglePin(_ row: DrawerSideChat) async {
        guard let engineVersion, canPin, pinningIDs.insert(row.id).inserted else { return }
        defer { pinningIDs.remove(row.id) }
        let generation = fetchGeneration
        do {
            _ = try await client.setPinned(id: row.id, pinned: row.pinned != true, engine: engineVersion)
            await fetch()
        } catch {
            if generation == fetchGeneration { failure = ownerFacingErrorText(for: error) }
        }
    }

    /// Deletes one conversation through `DELETE` and reloads the list,
    /// answering what the delete ended as. A 404 means another device
    /// already deleted it, which is the outcome asked for. A chat with a
    /// run in flight is refused with 409: the failure says to stop it first.
    ///
    /// The three outcomes differ where the drawer's root needs them to: a
    /// delete that never got an answer keeps the own-delete mark, because
    /// maxd may have deleted the chat after all (task 379, item 3).
    public func delete(id: String) async -> SideChatDelete {
        let generation = fetchGeneration
        do {
            try await client.deleteConversation(id: id)
        } catch MaxClientError.http(statusCode: 404, body: _) {
            // Already gone: reload below like a delete.
        } catch MaxClientError.http(statusCode: 409, body: _) {
            if generation == fetchGeneration {
                failure = workingChatDeleteRefusal()
            }
            return .kept
        } catch {
            if generation == fetchGeneration {
                failure = ownerFacingErrorText(for: error)
            }
            return isConnectionError(error) ? .unknown : .kept
        }
        if generation == fetchGeneration {
            failure = nil
        }
        await fetch()
        return .deleted
    }

    private func fetch() async {
        fetchGeneration += 1
        let generation = fetchGeneration
        let query = query
        let openConversationID = openConversationID
        do {
            async let listed = client.conversations(query: sideChatSearchQuery(query))
            async let info: VersionOut? = engineVersion != nil ? nil : try? await client.serverInfo()
            let conversations = try await listed
            let version = await info
            guard generation == fetchGeneration else { return }
            // A version check that fails leaves the last answer: the
            // list itself loaded, so its rows still show.
            if let version {
                engineVersion = version
            }
            rows = sideChatRows(
                from: conversations, excluding: openConversationID, locale: .current,
                scheduleHomeChat: engineVersion?.supports(.scheduleHomeChat) == true
            )
            failure = nil
        } catch is CancellationError {
            // A cancelled search is not the Mac not answering.
        } catch let error as URLError where error.code == .cancelled {
        } catch {
            if generation == fetchGeneration {
                failure = ownerFacingErrorText(for: error)
            }
        }
    }
}

/// What the owner reads when maxd refuses to delete a chat with a run in
/// flight (409): stop it first.
func workingChatDeleteRefusal() -> String {
    String(localized: "This chat is still working. Stop it first, then delete it.", table: "Chat", bundle: .module)
}
