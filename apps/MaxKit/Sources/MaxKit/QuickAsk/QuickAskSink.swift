import Foundation
import Observation

/// Where the quick-ask panel hands its question.
///
/// The panel holds no client: the app gives it a sink, and the sink decides
/// where the question goes. The Mac app uses `PendingQuickAskStore`: the main
/// window takes the question from it and sends it through its `ChatSession`
/// (`ChatSession.sendQuickAsk(_:language:)`).
@MainActor
public protocol QuickAskSink: AnyObject {
    func submit(_ submission: QuickAskSubmission) async
}

/// The sink the Mac app uses: it keeps the newest question until the main
/// window's chat takes it, and counts submissions so a watcher notices a
/// repeated question too.
@MainActor
@Observable
public final class PendingQuickAskStore: QuickAskSink {
    /// The question waiting for the chat screen. The newest one wins, so a
    /// second quick ask never sends the first one by surprise.
    public private(set) var pending: QuickAskSubmission?
    /// How many questions were submitted. It changes on every submission,
    /// including one equal to the last, so a view can react to each.
    public private(set) var revision = 0

    public init() {}

    public func submit(_ submission: QuickAskSubmission) async {
        pending = submission
        revision += 1
    }

    /// The waiting question, if any, and forgets it.
    public func take() -> QuickAskSubmission? {
        defer { pending = nil }
        return pending
    }
}
