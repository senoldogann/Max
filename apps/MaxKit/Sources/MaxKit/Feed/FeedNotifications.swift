import Foundation

/// The words of one local notification about a finished scheduled run.
public struct RunFinishedNotification: Equatable, Sendable {
    /// The run's prompt, or the app's own "Scheduled work" when none is left.
    public var title: String
    /// What the run answered, or the localized reason it did not finish.
    public var body: String

    public init(title: String, body: String) {
        self.title = title
        self.body = body
    }
}

/// The finished scheduled runs that are new since the last poll, oldest
/// first.
///
/// `GET /v1/feed` answers newest first, and the app posts one notification per
/// new row: posting them oldest first leaves the newest banner on top. An id
/// the caller has already seen never comes back here, and an id repeated
/// inside one answer is reported once.
public func newFinishedRuns(seenIDs: Set<String>, items: [FeedItem]) -> [FeedItem] {
    var reported = seenIDs
    let fresh = items.filter { reported.insert($0.id).inserted }
    return Array(fresh.reversed())
}

/// The title and body the app shows for one newly finished run.
///
/// The title is the run's prompt as it arrived, or the app's localized
/// "Scheduled work" when the engine kept only its English fallback. A finished
/// run shows its reply; a run that ended without one says "Finished." instead.
/// A failed or interrupted run shows the localized error, so the engine's
/// diagnostic never reaches a Turkish notification.
public func runFinishedNotification(
    _ item: FeedItem, locale: Locale
) -> RunFinishedNotification {
    let title = feedTitleText(for: item, locale: locale)
    guard item.status == .done else {
        return RunFinishedNotification(title: title, body: feedSummaryText(for: item, locale: locale))
    }
    let reply = item.summary.trimmingCharacters(in: .whitespacesAndNewlines)
    let body =
        reply.isEmpty
        ? String(localized: LocalizedStringResource("Finished.", table: "Feed", locale: locale, bundle: .module))
        : reply
    return RunFinishedNotification(title: title, body: body)
}
