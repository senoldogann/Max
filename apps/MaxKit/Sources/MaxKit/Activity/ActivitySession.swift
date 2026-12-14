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
    private var stepsRouteUnavailable = false

    public init(client: MaxClient, limit: Int) {
        self.client = client
        self.limit = limit
    }

    /// Older API 3 engines have no timeline. Keep their local run detail
    /// and do not probe that engine on every row tap. A vanished run's
    /// explicit "run not found" doesn't disable the route for other rows.
    func runSteps(id: String) async throws -> ActivityRunSteps? {
        guard !stepsRouteUnavailable else { return nil }
        do {
            return try await client.runSteps(id: id)
        } catch MaxClientError.http(404, let body) {
            let error = try? JSONDecoder().decode(MissingRunSteps.self, from: Data(body.utf8))
            stepsRouteUnavailable = error?.detail == "Not Found"
            return nil
        }
    }

    private struct MissingRunSteps: Decodable {
        let detail: String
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
