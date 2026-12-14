import Foundation
import Observation

/// The drawer's conversation list: loads it, searches it through the engine and
/// renames a row. The drawer only draws what this holds.
@MainActor
@Observable
public final class SideChatList {
    public private(set) var rows: [DrawerSideChat] = []
    /// Why the last load or rename failed; the drawer shows it under the list.
    public private(set) var failure: String?

    private let client: MaxClient
    private var query = ""
    private var openConversationID: String?
    /// The load that waits for the search pause, or the one in flight.
    private var pendingLoad: Task<Void, Never>?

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
        do {
            _ = try await client.renameConversation(id: id, title: trimmed)
            failure = nil
            await fetch()
        } catch {
            failure = ownerFacingErrorText(for: error)
        }
    }

    /// Pins or unpins one conversation through `PATCH` and reloads the list,
    /// so the row moves to its pinned place at once.
    public func setPinned(id: String, pinned: Bool) async {
        do {
            _ = try await client.setPinned(conversationID: id, pinned: pinned)
            failure = nil
            await fetch()
        } catch {
            failure = ownerFacingErrorText(for: error)
        }
    }

    /// Deletes one conversation through `DELETE` and reloads the list,
    /// answering whether the chat is gone. A 404 means another device
    /// already deleted it, which is the outcome asked for. A chat with a
    /// run in flight is refused with 409: the failure says to stop it first.
    public func delete(id: String) async -> Bool {
        do {
            try await client.deleteConversation(id: id)
        } catch MaxClientError.http(statusCode: 404, body: _) {
            // Already gone: reload below like a delete.
        } catch MaxClientError.http(statusCode: 409, body: _) {
            failure = workingChatDeleteRefusal()
            return false
        } catch {
            failure = ownerFacingErrorText(for: error)
            return false
        }
        failure = nil
        await fetch()
        return true
    }

    private func fetch() async {
        do {
            let conversations = try await client.conversations(query: sideChatSearchQuery(query))
            rows = sideChatRows(from: conversations, excluding: openConversationID, locale: .current)
            failure = nil
        } catch {
            failure = ownerFacingErrorText(for: error)
        }
    }
}

/// What the owner reads when maxd refuses to delete a chat with a run in
/// flight (409): stop it first.
func workingChatDeleteRefusal() -> String {
    String(localized: "This chat is still working. Stop it first, then delete it.", bundle: .module)
}
