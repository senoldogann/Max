import MaxKit
import SwiftUI

/// The two sheets of the iOS root, kept out of `IOSRootView`: the profile,
/// which opens on the segment it was asked for, and the settings sheet with
/// its unpair path. Both get the root's way back for an unavailable
/// connection; `unavailableButton` takes what closes the sheet first.
struct IOSRootSheets: ViewModifier {
    let connection: IOSConnection
    let chatSession: ChatSession?
    @Binding var profileSheetSegment: ProfileSegmentedBar.Segment?
    /// The file a tapped soul_changed push asked to see; the sheet takes it
    /// once and clears it, so the viewer opens for that tap only.
    @Binding var profileSoulFile: MemoryDocumentFile?
    @Binding var profileReportSelection: ReportProfileSelection?
    @Binding var isSettingsPresented: Bool
    let onOpenConversation: (String) -> Void
    let onUnpaired: () -> Void
    let unavailableButton: (@escaping () -> Void) -> IOSUnavailableButton?
    /// Problem reports, for the Settings toggle, row and counts.
    let reportCenter: IOSReportCenter
    /// The Settings row that opens the report sheet.
    let onReportProblem: () -> Void
    /// A sheet finished dismissing, so a waiting report can present.
    let onSheetDismissed: () -> Void

    func body(content: Content) -> some View {
        content
            .sheet(item: $profileSheetSegment, onDismiss: {
                profileSoulFile = nil
                profileReportSelection = nil
                onSheetDismissed()
            }) { segment in
                ProfileSheet(
                    connection: connection,
                    chatSession: chatSession,
                    initialSegment: segment,
                    initialSoulFile: profileSoulFile,
                    onOpenConversation: onOpenConversation,
                    unavailableButton: unavailableButton {
                        profileSoulFile = nil
                        profileSheetSegment = nil
                    },
                    onVisibleSegment: { visible in
                        guard profileSheetSegment == segment else { return }
                        profileReportSelection = ReportProfileSelection(
                            openedOn: segment.reportSegment, visible: visible.reportSegment
                        )
                    }
                )
                    .presentationDetents([.large])
            }
            .sheet(isPresented: $isSettingsPresented, onDismiss: onSheetDismissed) {
                SettingsSheet(
                    connection: connection,
                    onUnpaired: {
                        // The root's handler stops the chat before the
                        // pairing is forgotten.
                        isSettingsPresented = false
                        onUnpaired()
                    },
                    unavailableButton: unavailableButton { isSettingsPresented = false },
                    reportCenter: reportCenter,
                    onReportProblem: onReportProblem
                )
                    .presentationDetents([.large])
            }
    }
}
