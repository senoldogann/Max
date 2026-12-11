import Foundation
import MaxKit
import SwiftUI

/// The root view's problem-report logic: opening the sheet from a
/// shake or the Settings row, and the context the report carries.
/// The center and the outbox live in `IOSReportCenter`; this is the
/// thin adapter that reads the root's connection and visible screen.
extension IOSRootView {

    /// The report sheet for one presentation.
    func reportSheet(_ presentation: IOSReportPresentation) -> some View {
        IOSReportSheetView(center: reportCenter, presentation: presentation)
    }

    /// Opens the report sheet with the screenshot captured before
    /// it, from a shake or the Settings row. A second opening while
    /// the sheet is up or waiting to present does nothing, so the
    /// owner's half-written note is never replaced.
    func openReport(screenshotJPEG: Data?) {
        guard pendingReport == nil,
            let presentation = reportCenter.makePresentation(
                screenshotJPEG: screenshotJPEG, context: reportContext
            )
        else {
            return
        }
        isDrawerPresented = false
        if isSettingsPresented || profileSheetSegment != nil {
            // The report sheet presents from the root, so the sheet
            // that is up dismisses first and `sheetDismissed`
            // presents the report once it is gone.
            pendingReport = presentation
            isSettingsPresented = false
            profileSheetSegment = nil
        } else {
            reportCenter.presentation = presentation
        }
    }

    /// A root sheet finished dismissing: present the report that
    /// was waiting for it, if one was.
    func sheetDismissed() {
        guard let pendingReport else { return }
        self.pendingReport = nil
        reportCenter.presentation = pendingReport
    }

    /// The connection, client and screen as they stand now, in the
    /// report's terms. A connected root is usable; offline and
    /// unavailable keep their names, with an update-needed
    /// unavailable naming the version mismatch. Without a usable
    /// connection there is no client, so the report queues.
    private var reportContext: IOSReportContext {
        let screen = reportScreen
        let conversationID = screen == Destination.chat.rawValue
            ? chatSession?.openConversationID : nil
        switch connection {
        case .connected(let client, _):
            return IOSReportContext(
                root: .usable, chat: chatSession?.connectionState,
                client: client, versionsMatch: true,
                screen: screen, conversationID: conversationID
            )
        case .offline:
            return IOSReportContext(
                root: .offline, chat: chatSession?.connectionState,
                client: nil, versionsMatch: false,
                screen: screen, conversationID: conversationID
            )
        case .unavailable(_, .unavailableUpdateNeeded):
            return IOSReportContext(
                root: .needsUpdate, chat: chatSession?.connectionState,
                client: nil, versionsMatch: false,
                screen: screen, conversationID: conversationID
            )
        case .unpaired, .unavailable:
            return IOSReportContext(
                root: .unavailable, chat: chatSession?.connectionState,
                client: nil, versionsMatch: false,
                screen: screen, conversationID: conversationID
            )
        }
    }

    /// The visible screen's report name, inside the engine's
    /// `^[a-z][a-z0-9_.]{0,63}$`: the sheet that is up, else the
    /// drawer, else the selected tab.
    private var reportScreen: String {
        if isSettingsPresented {
            return "settings"
        }
        if let profileSheetSegment {
            return "profile.\(profileSegmentName(profileSheetSegment))"
        }
        if isDrawerPresented {
            return "drawer"
        }
        return selection.rawValue
    }

    /// A profile segment's report name, in snake case where the
    /// segment's own raw value is not.
    private func profileSegmentName(
        _ segment: ProfileSegmentedBar.Segment
    ) -> String {
        switch segment {
        case .activity: return "activity"
        case .approvals: return "approvals"
        case .liveView: return "live_view"
        case .schedules: return "schedules"
        case .soulAndMemory: return "soul_and_memory"
        }
    }
}
