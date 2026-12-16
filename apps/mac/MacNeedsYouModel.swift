import Foundation
import MaxKit
import Observation

/// What the Mac's Needs you rail entry and list sheet show.
///
/// The engine is the state: each load replaces the list with its answer. A 404
/// or a missing capability means an older engine without the route, so the
/// entry shows no count and the sheet says the engine is older instead of
/// failing. Any other error keeps the last list and offers Try again.
@MainActor
@Observable
final class MacNeedsYouModel {
    private(set) var list: NeedsYouList?
    private(set) var isLoading = false
    private(set) var isUnavailable = false
    private(set) var failure: String?

    /// The count the rail entry shows: zero while the engine is older.
    var count: Int { isUnavailable ? 0 : list?.count ?? 0 }

    /// The list oldest first, as the engine sent it.
    var items: [NeedsYouItem] { list?.items ?? [] }

    /// What the sheet shows; a failed refresh marks the cached list stale
    /// instead of letting an empty one read as all clear (task 919).
    var sheetState: NeedsYouSheetState {
        .resolve(
            isLoading: isLoading, isUnavailable: isUnavailable, list: list, failure: failure
        )
    }

    func load(client: MaxClient) async {
        guard !isLoading else { return }
        isLoading = true
        defer { isLoading = false }
        do {
            let engine = try await client.serverInfo()
            list = try await client.needsYou(engine: engine)
            isUnavailable = false
            failure = nil
        } catch {
            if isMissingCapability(error) {
                list = nil
                isUnavailable = true
                failure = nil
            } else {
                failure = ownerFacingErrorText(for: error)
            }
        }
    }

    private func isMissingCapability(_ error: Error) -> Bool {
        if error is EngineCapabilityMissing { return true }
        if case MaxClientError.http(let statusCode, _) = error { return statusCode == 404 }
        return false
    }
}

/// One row's kind in the owner's language.
