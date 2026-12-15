import Foundation
import Observation

/// The Ideas screen's suggestions: loads them, dismisses one, and asks
/// Max for new ones. Tapping an idea puts it in the chat composer and
/// dismisses it here, so it is not offered again; nothing runs until the
/// owner sends it.
///
/// A thin adapter over `MaxClient`: the row words are the pure
/// `ideaRowModel` function.
@MainActor
@Observable
public final class IdeasSession {
    /// The open ideas, in the engine's order.
    public private(set) var ideas: [Idea] = []
    /// True while a fetch is in flight.
    public private(set) var isLoading = false
    /// True while a refresh run is being followed to its end.
    public private(set) var isRefreshing = false
    /// The idea a dismiss is in flight for, or nil.
    public private(set) var actingIdeaID: String?
    /// Why the last fetch failed, or nil.
    public private(set) var failure: String?
    /// Why the last dismiss or refresh failed, or nil. Kept apart
    /// from `failure` so a failed action never reads as a list that could
    /// not load.
    public private(set) var actionFailure: String?
    /// True once a fetch has succeeded, so the screen can tell an
    /// empty list from an unloaded one. Derived from `loadedAt`, so
    /// the two never disagree.
    public var hasLoaded: Bool { loadedAt != nil }

    /// When the last fetch succeeded; a failed one leaves it, so the next
    /// appearance tries again. Not observed: no view reads it.
    @ObservationIgnored private var loadedAt: Date?
    /// Counts the changes this session has made to the list. A load
    /// carries the count from when it began; if an idea was dismissed
    /// while it was in flight, its answer is older than that change
    /// and is dropped instead of bringing the idea back (task 434).
    @ObservationIgnored private var changeGeneration = 0

    private let client: MaxClient

    public init(client: MaxClient) {
        self.client = client
    }

    /// The failure to show as one line under the screen title: an
    /// action's, or a fetch's while rows stay on screen. A fetch that fails
    /// with nothing on screen is the full-area state instead.
    public var inlineFailure: String? {
        actionFailure ?? (ideas.isEmpty ? nil : failure)
    }

    /// Fetches the open ideas. A failure keeps the rows already shown and
    /// sets `failure`; a fresh fetch also clears an earlier action's
    /// failure. A second load while one is running is ignored. An
    /// answer older than a dismiss made while it was in flight is
    /// dropped, and a cancelled load shows no failure.
    public func load() async {
        guard !isLoading else { return }
        isLoading = true
        failure = nil
        actionFailure = nil
        let generation = changeGeneration
        do {
            let fetched = try await client.ideas()
            guard generation == changeGeneration else {
                isLoading = false
                return
            }
            ideas = fetched
            loadedAt = .now
        } catch is CancellationError {
        } catch let error as URLError where error.code == .cancelled {
        } catch {
            if generation == changeGeneration {
                failure = ownerFacingErrorText(for: error)
            }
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

    /// Dismisses one idea and removes its row. Returns true when it was
    /// dismissed; a refusal lands in `actionFailure` and the row stays.
    public func dismiss(_ idea: Idea) async -> Bool {
        guard actingIdeaID == nil else { return false }
        actingIdeaID = idea.id
        actionFailure = nil
        do {
            try await client.dismissIdea(id: idea.id)
            changeGeneration += 1
            ideas.removeAll { $0.id == idea.id }
            actingIdeaID = nil
            return true
        } catch {
            actionFailure = ownerFacingErrorText(for: error)
            actingIdeaID = nil
            return false
        }
    }

    /// Asks Max for new ideas, follows the generation run to its end over
    /// the run event stream, then reloads the list. A run that ends in
    /// error lands in `actionFailure`; the list still reloads, because a
    /// batch may have been published before the error.
    public func refresh() async {
        guard !isRefreshing else { return }
        isRefreshing = true
        actionFailure = nil
        var refreshFailure: String?
        do {
            let runID = try await client.refreshIdeas()
            for try await event in client.events(runID: runID) {
                if case .error(let code, let message, let detail) = event {
                    refreshFailure = runErrorText(
                        for: MessageFailureOut(code: code, message: message, errorDetail: detail),
                        locale: .current
                    )
                }
            }
        } catch {
            refreshFailure = ownerFacingErrorText(for: error)
        }
        isRefreshing = false
        await load()
        actionFailure = refreshFailure
    }
}
