import Foundation
import Observation

/// The activity list: it loads on appear, and again when the owner asks.
///
/// A thin adapter: the rows arrive from `MaxClient` and the screen reads plain state.
@MainActor
@Observable
public final class ActivitySession {
    /// The rows, newest first.
    public private(set) var items: [ActivityItem] = []
    /// True while a fetch is in flight.
    public private(set) var isLoading = false
    /// Why the last fetch failed, or nil.
    public private(set) var errorText: String?
    /// True once a fetch has finished, so the screen can tell an empty feed from an unloaded one.
    public private(set) var hasLoaded = false

    private let client: MaxClient
    private let limit: Int
    /// The engine's version answer, read once for the guarded steps route.
    private var engineInfo: VersionOut?

    public init(client: MaxClient, limit: Int) {
        self.client = client
        self.limit = limit
    }

    /// One run's steps, grouped by agent; nil when they could not be
    /// loaded or the engine does not list `activity_run_steps` (the
    /// sheet then shows no steps, and an older engine is never asked).
    public func loadSteps(runID: String) async -> RunSteps? {
        if engineInfo == nil {
            engineInfo = try? await client.serverInfo()
        }
        guard let engineInfo else { return nil }
        return try? await client.listRunSteps(runID: runID, engine: engineInfo)
    }

    /// Fetches the newest rows. A failure keeps the rows already shown and sets `errorText`.
    public func load() async {
        guard !isLoading else { return }
        isLoading = true
        errorText = nil
        do {
            items = try await client.listActivity(limit: limit)
            hasLoaded = true
        } catch {
            errorText = ownerFacingErrorText(for: error)
        }
        isLoading = false
    }
}
