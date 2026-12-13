import Foundation

/// What Spotlight is told to hold: the chats to index and the conversations
/// whose results must go.
///
/// The decision of what changed lives in `SpotlightChatIndex`, so a test
/// can drive it with this protocol and check the calls without CoreSpotlight
/// or a device.
public protocol SpotlightChatIndexing: Sendable {
    /// Indexes these chats, replacing the result of the same identifier.
    func index(_ chats: [SpotlightChat]) async
    /// Removes the results of these conversations.
    func remove(conversationIDs: [String]) async
    /// Removes every chat result Max ever indexed, in every run.
    func removeAllChats() async
}

/// Keeps Spotlight in step with the chats the app knows: indexes the ones
/// it has and removes the ones that left the list.
///
/// The app hands it the whole list each time the list loads, so the index
/// never keeps a chat the engine no longer has, and a chat that only
/// changed its title is replaced under the same identifier.
public actor SpotlightChatIndex {
    private let sink: any SpotlightChatIndexing
    /// The conversations this run believes are indexed; nil until the first
    /// list arrives, because results from an earlier run are unknown.
    private var indexed: Set<String>?

    public init(sink: any SpotlightChatIndexing) {
        self.sink = sink
    }

    /// Makes Spotlight hold exactly `chats`: the conversations that left
    /// the list are removed first, then every chat is indexed.
    ///
    /// The first list of a run clears the whole domain before indexing: a
    /// chat deleted while the app was closed (from the phone, say) left a
    /// result this run never heard of, and it would open a chat that is gone.
    public func replaceAll(with chats: [SpotlightChat]) async {
        let current = uniqueChats(chats)
        let ids = Set(current.map(\.conversationID))
        if indexed == nil {
            await sink.removeAllChats()
        }
        let removed = (indexed ?? []).subtracting(ids).sorted()
        if !removed.isEmpty {
            await sink.remove(conversationIDs: removed)
        }
        if !current.isEmpty {
            await sink.index(current)
        }
        indexed = ids
    }

    /// Forgets every chat result, for unpairing: the results would open
    /// chats this device can no longer reach.
    public func removeAll() async {
        await sink.removeAllChats()
        indexed = []
    }

    /// The conversations this index believes Spotlight holds. For tests and
    /// diagnostics only.
    public func indexedConversationIDs() -> [String] {
        (indexed ?? []).sorted()
    }
}

/// The chats without repeats, first one wins, so two rows for one
/// conversation never index twice.
func uniqueChats(_ chats: [SpotlightChat]) -> [SpotlightChat] {
    var seen = Set<String>()
    return chats.filter { seen.insert($0.conversationID).inserted }
}
