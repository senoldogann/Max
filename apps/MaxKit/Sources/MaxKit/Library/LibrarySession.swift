import Foundation
import Observation

/// Which half of the Library the screen shows: the file rows or the
/// media grid. The segmented capsule in `LibraryScreen` switches it;
/// the session keeps the choice across segment switches.
public enum LibraryTab: String, CaseIterable, Identifiable, Sendable {
    case files
    case media

    public var id: String { rawValue }

    var title: LocalizedStringResource {
        switch self {
        case .files: return localized("Files", table: "Library")
        case .media: return localized("Media", table: "Library")
        }
    }
}

/// The Library screen's items: the newest page loads on appear, and the
/// window grows when the owner scrolls to the end. The engine's listing is
/// one window of the newest rows (there is no cursor yet), so loading more
/// asks again with a bigger limit; the engine caps the limit at 200.
///
/// A thin adapter over `MaxClient`: the grouping the screen reads is the
/// pure `libraryDaySections` and `splitLibraryItems`. The listing sits
/// behind the `library` version feature, so an engine that does not list
/// it gets no request.
@MainActor
@Observable
public final class LibrarySession {
    /// The items, newest first.
    public private(set) var items: [LibraryEntry] = []
    /// True while a fetch is in flight.
    public private(set) var isLoading = false
    /// True while a load-more fetch is in flight, apart from a fresh
    /// load: the end of the list rests without the screen reading as
    /// loading.
    public private(set) var isLoadingMore = false
    /// Why the last fetch failed, or nil.
    public private(set) var failure: String?
    /// True once a fetch has succeeded, so the screen can tell an
    /// empty list from an unloaded one. Derived from `loadedAt`, so
    /// the two never disagree.
    public var hasLoaded: Bool { loadedAt != nil }
    /// True when the engine does not list the `library` feature, so
    /// the screen says so instead of showing an empty list forever.
    public private(set) var isUnavailable = false
    /// The source filter the screen shows, kept here so switching
    /// segments and back keeps the owner's choice.
    public var filter: LibrarySourceFilter = .all
    /// The Files or Media tab the screen shows, kept here for the
    /// same reason as the filter.
    public var tab: LibraryTab = .files
    /// The attachment bytes behind the media grid and the detail
    /// view, cached for this session like the chat's loader. It
    /// asks for nothing until the version answer lists
    /// `attachments`.
    public let attachments: AttachmentLoader
    /// True while older items may still sit past the loaded window:
    /// the last fetch filled the limit it asked for and that limit
    /// is under the engine's cap. The screen reads it to offer
    /// Load More instead of claiming nothing matches.
    public private(set) var canLoadMore = false
    /// The engine's listing cap (`api/library.py`): a limit past
    /// it is a 422, so the window never asks beyond it.
    static let maxLimit = 200

    /// When the last fetch succeeded; a failed one leaves it, so the next
    /// appearance tries again. Not observed: no view reads it.
    @ObservationIgnored private var loadedAt: Date?
    /// The engine's version answer, fetched on the first load: the listing
    /// is served only when it lists the `library` feature, so an engine
    /// without it is never asked. Not observed: no view reads it.
    @ObservationIgnored private var engine: VersionOut?
    /// Whether the standing failure came from a load-more, so a
    /// retry grows the window again instead of shrinking it back
    /// to the first page. Not observed: no view reads it.
    @ObservationIgnored private var failedLoadMore = false

    private let client: MaxClient
    /// How many rows one load asks for; a load-more asks again for this
    /// many more, up to the engine's cap.
    private let pageLimit: Int

    public init(client: MaxClient, limit: Int) {
        self.client = client
        self.pageLimit = limit
        self.attachments = AttachmentLoader(client: client)
    }

    /// Fetches the newest page. A failure keeps the rows already shown and
    /// sets `failure`; an engine that does not list the `library` feature
    /// sets `isUnavailable` instead, so the screen can say so. A second
    /// load while one is running is ignored, and a load-more in flight
    /// finishes first.
    public func load() async {
        guard !isLoading, !isLoadingMore else { return }
        isLoading = true
        failure = nil
        do {
            let limit = min(pageLimit, Self.maxLimit)
            items = try await fetch(limit: limit)
            canLoadMore = items.count >= limit && limit < Self.maxLimit
            failedLoadMore = false
            loadedAt = .now
            isUnavailable = false
        } catch is EngineCapabilityMissing {
            isUnavailable = true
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

    /// Grows the window when the list reaches its end. A failure keeps the
    /// rows and sets `failure`. Ignored before a load and while a fetch is
    /// in flight.
    public func loadMore() async {
        guard hasLoaded, canLoadMore, !isLoading, !isLoadingMore else { return }
        guard
            let limit = libraryNextLimit(
                currentCount: items.count, pageLimit: pageLimit, maxLimit: Self.maxLimit
            )
        else {
            canLoadMore = false
            return
        }
        isLoadingMore = true
        failure = nil
        defer { isLoadingMore = false }
        do {
            let fetched = try await fetch(limit: limit)
            failedLoadMore = false
            canLoadMore = fetched.count >= limit && limit < Self.maxLimit
            guard fetched.count > items.count else { return }
            items = fetched
            isUnavailable = false
        } catch is EngineCapabilityMissing {
            isUnavailable = true
        } catch {
            failedLoadMore = true
            failure = ownerFacingErrorText(for: error)
        }
    }

    /// Retries whichever fetch failed: a load-more failure grows
    /// the window again, keeping the rows already loaded.
    public func retry() async {
        if failedLoadMore {
            await loadMore()
        } else {
            await load()
        }
    }

    /// One listing request behind the `library` feature. The version answer
    /// is fetched once and reused.
    private func fetch(limit: Int) async throws -> [LibraryEntry] {
        let version: VersionOut
        if let engine {
            version = engine
        } else {
            version = try await client.serverInfo()
            engine = version
            attachments.record(engine: version)
        }
        return try await client.library(limit: limit, engine: version)
    }
}

/// The limit one load-more asks for: the window grown by a page,
/// capped at the engine's maximum so reaching or crossing it never
/// earns a 422 (task 863, dot's audit of #1007). Nil when the
/// window already sits at the cap and there is nothing more to ask.
public func libraryNextLimit(currentCount: Int, pageLimit: Int, maxLimit: Int) -> Int? {
    let next = min(currentCount + pageLimit, maxLimit)
    return next > currentCount ? next : nil
}
