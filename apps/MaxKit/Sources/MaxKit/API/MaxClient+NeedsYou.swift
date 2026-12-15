import Foundation

/// The Needs you list: `GET /v1/needs-you` (task 334).
///
/// The route is plain and device-authenticated with no capability guard;
/// an engine without it answers 404, which the caller reads as an older
/// engine and hides the entry.
extension MaxClient {

    /// Everything waiting on the owner, oldest first, with its count.
    public func needsYou() async throws -> NeedsYouList {
        try await perform(.get, path: "v1/needs-you")
    }
}
