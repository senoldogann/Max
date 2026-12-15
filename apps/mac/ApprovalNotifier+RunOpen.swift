import AppKit
import Foundation

/// A click on a finished scheduled run's notification (task 567), split
/// out of `ApprovalNotifier` so neither file passes 400 lines.
extension ApprovalNotifier {
    /// The finished run whose notification was clicked, once.
    func consumeRunOpenRequest() -> (conversationID: String, runID: String?)? {
        defer { pendingRunOpenRequest = nil }
        return pendingRunOpenRequest
    }

    /// Focuses the main window and asks the root view to open the run's
    /// home chat at that run. Internal, because a click on the run's
    /// banner arrives in `ApprovalNotifier+Responses.swift`.
    func openRun(conversationID: String, runID: String?) {
        pendingRunOpenRequest = (conversationID, runID)
        runOpenRequestCount += 1
        NSApp.activate()
        AppWindows.main?.makeKeyAndOrderFront(nil)
    }
}
