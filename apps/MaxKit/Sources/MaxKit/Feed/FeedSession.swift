import Foundation
import Observation

/// The Feed screen's finished scheduled work: it loads on appear, and
/// again when the owner pulls to refresh.
///
/// A thin adapter over `MaxClient`: the row words are the pure
/// `feedRowModel` function.
@MainActor
@Observable
public final class FeedSession {
    /// The rows, newest first.
    public private(set) var items: [FeedItem] = []
    /// True while a fetch is in flight.
    public private(set) var isLoading = false
    /// Why the last fetch failed, or nil.
    public private(set) var failure: String?
    /// True once a fetch has finished, so the screen can tell an empty
    /// feed from an unloaded one.
    public private(set) var hasLoaded = false

    private let client: MaxClient
    private let limit: Int

    public init(client: MaxClient, limit: Int) {
        self.client = client
        self.limit = limit
    }

    /// Fetches the newest rows. A failure keeps the rows already shown
    /// and sets `failure`. A second load while one is running is ignored.
    public func load() async {
        guard !isLoading else { return }
        isLoading = true
        failure = nil
        do {
            items = try await client.feed(limit: limit)
            hasLoaded = true
        } catch {
            failure = ownerFacingErrorText(for: error)
        }
        isLoading = false
    }
}
