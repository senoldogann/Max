import Foundation
import Observation

/// The Recent changes list's rows: the newest page loads on appear, and
/// "Show more" pages backwards with the engine's `before` cursor.
///
/// A thin adapter over `MaxClient`. The listing sits behind the
/// `memory_changes` version feature: an engine that does not list it
/// gets no request and the list stays hidden (`isAvailable` false),
/// which is not a failure to read.
@MainActor
@Observable
public final class MemoryChangesSession {
    /// The changes, newest first.
    public private(set) var changes: [MemoryChange] = []
    /// True while a fetch is in flight.
    public private(set) var isLoading = false
    /// True while a load-more fetch is in flight, apart from a fresh
    /// load: the end of the list rests without the screen reading as
    /// loading.
    public private(set) var isLoadingMore = false
    /// Why the last fetch failed, or nil.
    public private(set) var failure: String?
    /// False once the engine's version answer shows no
    /// `memory_changes` feature: the list hides instead of erroring.
    /// True until then, so a capable engine's list does not flash in.
    public private(set) var isAvailable = true
    /// True once a fetch has succeeded, so the screen can tell an
    /// empty list from an unloaded one. Derived from `loadedAt`, so
    /// the two never disagree.
    public var hasLoaded: Bool { loadedAt != nil }
    /// True when an older page exists behind the cursor.
    public var hasMore: Bool { nextBefore != nil }

    /// When the last fetch succeeded; a failed one leaves it, so the next
    /// appearance tries again. Not observed: no view reads it.
    @ObservationIgnored private var loadedAt: Date?
    /// The engine's version answer, fetched on the first load: the
    /// listing is served only when it lists the `memory_changes`
    /// feature, so an engine without it is never asked. Not observed:
    /// no view reads it.
    @ObservationIgnored private var engine: VersionOut?
    /// The cursor for the next older page, from the last fetch.
    @ObservationIgnored private var nextBefore: Int?

    private let client: MaxClient
    /// How many rows one page asks for.
    private let pageLimit: Int

    public init(client: MaxClient, limit: Int = 20) {
        self.client = client
        self.pageLimit = limit
    }

    /// Fetches the newest page. A failure keeps the rows already shown
    /// and sets `failure`; an engine without the feature hides the
    /// list. A second load while one is running is ignored, and a
    /// load-more in flight finishes first.
    public func load() async {
        guard !isLoading, !isLoadingMore else { return }
        isLoading = true
        failure = nil
        do {
            let page = try await fetch(before: nil)
            changes = page.changes
            nextBefore = page.nextBefore
            isAvailable = true
            loadedAt = .now
        } catch is EngineCapabilityMissing {
            isAvailable = false
        } catch {
            failure = ownerFacingErrorText(for: error)
        }
        isLoading = false
    }

    /// Loads when the screen appears, unless the last load is younger
    /// than `screenFreshnessInterval`: switching back to the screen
    /// shows the rows already there instead of fetching and rebuilding
    /// them.
    public func loadIfStale(now: Date) async {
        guard needsReloadOnAppear(
            loadedAt: loadedAt, now: now, maxAge: screenFreshnessInterval
        ) else { return }
        await load()
    }

    /// Appends the next older page. A failure keeps the rows and sets
    /// `failure`. Ignored before a load, at the end of the history, and
    /// while a fetch is in flight.
    public func loadMore() async {
        guard hasLoaded, let cursor = nextBefore, !isLoading, !isLoadingMore else { return }
        isLoadingMore = true
        failure = nil
        defer { isLoadingMore = false }
        do {
            let page = try await fetch(before: cursor)
            changes += page.changes
            nextBefore = page.nextBefore
        } catch is EngineCapabilityMissing {
            isAvailable = false
        } catch {
            failure = ownerFacingErrorText(for: error)
        }
    }

    /// One listing request behind the `memory_changes` feature. The
    /// version answer is fetched once and reused.
    private func fetch(before: Int?) async throws -> MemoryChangesPage {
        let version: VersionOut
        if let engine {
            version = engine
        } else {
            version = try await client.serverInfo()
            engine = version
        }
        return try await client.memoryChanges(limit: pageLimit, before: before, engine: version)
    }
}
