import MaxKit
import SwiftUI

/// The inspector's open and close actions, split out of
/// `MacRootView.swift` so that file stays under the size rule. The
/// members are internal, not private, because the root's body, the
/// columns and the rail call them from their files.
extension MacRootView {
    /// A waiting-notification click: the chat, with the Approvals panel open.
    /// With an approval id, from an activity row, the panel opens on that row.
    func openApprovalsPanel(approvalID: String?) {
        highlightedApprovalID = approvalID
        selection = .chat
        inspectorPanel = .approvals
        showInspector = true
    }

    /// An activity row waiting on an approval: the Approvals panel, opened on it.
    func openApprovalFromActivity(_ id: String) {
        openApprovalsPanel(approvalID: id)
    }

    /// Shows or hides the inspector. Opening it while approvals wait shows
    /// them, since the avatar's badge is what invited the click.
    func toggleInspector() {
        if showInspector {
            showInspector = false
            return
        }
        if approvalNotifier.pendingCount > 0 {
            inspectorPanel = .approvals
        }
        showInspector = true
    }
}
