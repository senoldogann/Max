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
    /// True once a fetch has succeeded, so the screen can tell an
    /// empty feed from an unloaded one. Derived from `loadedAt`, so
    /// the two never disagree.
    public var hasLoaded: Bool { loadedAt != nil }

    /// When the last fetch succeeded; a failed one leaves it, so the next
    /// appearance tries again. Not observed: no view reads it.
    @ObservationIgnored private var loadedAt: Date?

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
            loadedAt = .now
        } catch {
            failure = ownerFacingErrorText(for: error)
        }
        isLoading = false
    }

    /// Loads when the screen appears, unless the last load is younger than
    /// `screenFreshnessInterval`: switching back to the screen shows the
    /// rows already there instead of fetching and rebuilding them.
    public func loadIfStale(now: Date) async {
        guard needsReloadOnAppear(
            loadedAt: loadedAt, now: now, maxAge: screenFreshnessInterval
        ) else { return }
        await load()
    }
}
