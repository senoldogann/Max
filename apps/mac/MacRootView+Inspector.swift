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

    /// The rail avatar menu's Soul and Memory item: the inspector on
    /// its Memory segment, over whichever page shows, as the rail
    /// avatar's old toggle opened it (task 854). Only while maxd
    /// answers, like the toggle.
    func openMemoryPanel() {
        guard inspectorAvailable else { return }
        inspectorPanel = .memory
        showInspector = true
    }

    /// The rail avatar menu's Approvals item, shown only while
    /// approvals wait (its badge counts them): the inspector on its
    /// Approvals segment, over whichever page shows, as Soul and
    /// Memory opens its segment (task 854). Only while maxd answers.
    func openApprovalsSegment() {
        guard inspectorAvailable else { return }
        highlightedApprovalID = nil
        inspectorPanel = .approvals
        showInspector = true
    }

    /// Shows or hides the inspector. Opening it while approvals wait shows
    /// them, since the avatar's badge is what invited the click.
    /// Whether the inspector can show at all: only while maxd answers.
    /// Toggling it earlier left a scrim over nothing, or a lone
    /// separator beside a panel that never rendered (task 669).
    var inspectorAvailable: Bool {
        if case .ready = connection { return true }
        return false
    }

    func toggleInspector() {
        if showInspector {
            showInspector = false
            return
        }
        guard inspectorAvailable else { return }
        if approvalNotifier.pendingCount > 0 {
            inspectorPanel = .approvals
        }
        showInspector = true
    }
}
