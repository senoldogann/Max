import Foundation
import Observation

/// The drawer's conversation list: loads it, filters it for the search field and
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
            failure = error.localizedDescription
        }
    }

    private func fetch() async {
        do {
            let conversations = try await client.conversations(query: sideChatSearchQuery(query))
            rows = sideChatRows(
                from: conversations, excluding: openConversationID, query: query
            )
            failure = nil
        } catch {
            failure = error.localizedDescription
        }
    }
}
