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

    /// Opens the run's home chat at that run, or only brings Max forward
    /// when the notification names no chat.
    nonisolated func openRunFromNotification(_ userInfo: [AnyHashable: Any]) {
        let conversationID = userInfo[RunNotifier.conversationIDKey] as? String
        let runID = userInfo[RunNotifier.runIDKey] as? String
        Task { @MainActor in
            if let conversationID, !conversationID.isEmpty {
                self.openRun(conversationID: conversationID, runID: runID)
            } else {
                NSApp.activate()
            }
        }
    }

    /// Focuses the main window and asks the root view to open the run's
    /// home chat at that run.
    private func openRun(conversationID: String, runID: String?) {
        pendingRunOpenRequest = (conversationID, runID)
        runOpenRequestCount += 1
        NSApp.activate()
        AppWindows.main?.makeKeyAndOrderFront(nil)
    }
}
