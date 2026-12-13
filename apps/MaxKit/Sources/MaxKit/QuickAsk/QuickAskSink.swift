import Foundation
import Observation

/// Where the quick-ask panel hands its question.
///
/// The panel holds no client: the app gives it a sink, and the sink decides
/// where the question goes. The chat screen's half, sending the question to
/// maxd, lands with the API client; until then the app uses
/// `PendingQuickAskStore`.
@MainActor
public protocol QuickAskSink: AnyObject {
    func submit(_ submission: QuickAskSubmission) async
}

/// The sink the Mac app starts with: it keeps the newest question until the
/// chat screen takes it.
@MainActor
@Observable
public final class PendingQuickAskStore: QuickAskSink {
    /// The question waiting for the chat screen. The newest one wins, so a
    /// second quick ask never sends the first one by surprise.
    public private(set) var pending: QuickAskSubmission?

    public init() {}

    public func submit(_ submission: QuickAskSubmission) async {
        pending = submission
    }

    /// The waiting question, if any, and forgets it.
    public func take() -> QuickAskSubmission? {
        defer { pending = nil }
        return pending
    }
}
