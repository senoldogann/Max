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
        if isSettingsPresented || profileSheetSegment != nil || pendingProfileSegment != nil {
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

    /// A root sheet finished dismissing: present what was waiting for
    /// it, the report first (a shake is the later ask and drops a
    /// queued profile segment), else the profile segment a push tap
    /// queued behind Settings (task 433, M98).
    func sheetDismissed() {
        if let pendingReport {
            self.pendingReport = nil
            pendingProfileSegment = nil
            reportCenter.presentation = pendingReport
            return
        }
        guard let pendingProfileSegment else { return }
        self.pendingProfileSegment = nil
        profileSheetSegment = pendingProfileSegment
    }

    /// The connection and screen as they stand now, in the report's
    /// terms. A connected root is usable; offline and unavailable keep
    /// their names, with an update-needed unavailable naming the
    /// version mismatch.
    private var reportContext: IOSReportContext {
        let screen = reportScreen
        let conversationID = screen == Destination.chat.rawValue
            ? chatSession?.openConversationID : nil
        switch connection {
        case .connected:
            return IOSReportContext(
                root: .usable, chat: chatSession?.connectionState,
                screen: screen, conversationID: conversationID
            )
        case .offline:
            return IOSReportContext(
                root: .offline, chat: chatSession?.connectionState,
                screen: screen, conversationID: conversationID
            )
        case .unavailable(_, .unavailableUpdateNeeded):
            return IOSReportContext(
                root: .needsUpdate, chat: chatSession?.connectionState,
                screen: screen, conversationID: conversationID
            )
        case .unpaired, .unavailable:
            return IOSReportContext(
                root: .unavailable, chat: chatSession?.connectionState,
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
            let opening = profileSheetSegment.reportSegment
            return profileReportSelection?.screen(openedOn: opening) ?? opening.screen(in: .profile)
        }
        if isDrawerPresented {
            return "drawer"
        }
        return selection.rawValue
    }

}
