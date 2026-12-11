import Foundation
import Observation

/// The Ideas screen's suggestions: loads them, accepts or dismisses one,
/// and asks Max for new ones.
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
    /// The idea an accept or dismiss is in flight for, or nil.
    public private(set) var actingIdeaID: String?
    /// Why the last action failed, or nil.
    public private(set) var failure: String?
    /// True once a fetch has finished, so the screen can tell an empty
    /// list from an unloaded one.
    public private(set) var hasLoaded = false

    private let client: MaxClient

    public init(client: MaxClient) {
        self.client = client
    }

    /// Fetches the open ideas. A failure keeps the rows already shown and
    /// sets `failure`. A second load while one is running is ignored.
    public func load() async {
        guard !isLoading else { return }
        isLoading = true
        failure = nil
        do {
            ideas = try await client.ideas()
            hasLoaded = true
        } catch {
            failure = ownerFacingErrorText(for: error)
        }
        isLoading = false
    }

    /// Accepts one idea and removes its row. Returns what was created, or
    /// nil when maxd refused; its message lands in `failure` and the row
    /// stays.
    public func accept(_ idea: Idea) async -> AcceptedIdea? {
        guard actingIdeaID == nil else { return nil }
        actingIdeaID = idea.id
        failure = nil
        do {
            let accepted = try await client.acceptIdea(id: idea.id)
            ideas.removeAll { $0.id == idea.id }
            actingIdeaID = nil
            return accepted
        } catch {
            failure = ownerFacingErrorText(for: error)
            actingIdeaID = nil
            return nil
        }
    }

    /// Dismisses one idea and removes its row. Returns true when it was
    /// dismissed; a refusal lands in `failure` and the row stays.
    public func dismiss(_ idea: Idea) async -> Bool {
        guard actingIdeaID == nil else { return false }
        actingIdeaID = idea.id
        failure = nil
        do {
            try await client.dismissIdea(id: idea.id)
            ideas.removeAll { $0.id == idea.id }
            actingIdeaID = nil
            return true
        } catch {
            failure = ownerFacingErrorText(for: error)
            actingIdeaID = nil
            return false
        }
    }

    /// Asks Max for new ideas, follows the generation run to its end over
    /// the run event stream, then reloads the list. A run that ends in
    /// error lands in `failure`; the list still reloads, because a batch
    /// may have been published before the error.
    public func refresh() async {
        guard !isRefreshing else { return }
        isRefreshing = true
        failure = nil
        do {
            let runID = try await client.refreshIdeas()
            for try await event in client.events(runID: runID) {
                if case .error(let code, let message, let detail) = event {
                    failure = runErrorText(
                        for: MessageFailureOut(code: code, message: message, errorDetail: detail),
                        locale: .current
                    )
                }
            }
        } catch {
            failure = ownerFacingErrorText(for: error)
        }
        isRefreshing = false
        let refreshFailure = failure
        await load()
        if failure == nil {
            failure = refreshFailure
        }
    }
}
