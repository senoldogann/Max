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
    @State private var showPermissions = false
    let onOpenConversation: (String, LibraryChatTarget?) -> Void
    let onUnpaired: () -> Void
    let unavailableButton: (@escaping () -> Void) -> IOSUnavailableButton?
    /// Problem reports, for the Settings toggle, row and counts.
    let reportCenter: IOSReportCenter
    /// The Settings row that opens the report sheet.
    let onReportProblem: () -> Void
    /// A sheet finished dismissing, so a waiting report can present.
    let onSheetDismissed: () -> Void

    /// The profile sheet's item: one identity for every segment, so a
    /// tab switch changes the content and never re-presents the sheet.
    private var profileItem: Binding<ProfileSheetItem<ProfileSegmentedBar.Segment>?> {
        Binding(
            get: { profileSheetSegment.map { ProfileSheetItem(segment: $0) } },
            set: { profileSheetSegment = $0?.segment }
        )
    }

    func body(content: Content) -> some View {
        content
            .sheet(item: profileItem, onDismiss: {
                profileSoulFile = nil
                profileReportSelection = nil
                if showPermissions { isSettingsPresented = true } else { onSheetDismissed() }
            }) { item in
                ProfileSheet(
                    connection: connection,
                    chatSession: chatSession,
                    // The root's one segment value: the sheet reads
                    // the segment a push asked for and writes manual
                    // changes back, so the root tracks what is shown
                    // (task 433, slice 3). The captured item is only
                    // the fallback while the sheet dismisses.
                    segment: Binding(
                        get: { profileSheetSegment ?? item.segment },
                        set: { profileSheetSegment = $0 }
                    ),
                    initialSoulFile: profileSoulFile,
                    onOpenConversation: onOpenConversation,
                    unavailableButton: unavailableButton {
                        profileSoulFile = nil
                        profileSheetSegment = nil
                    },
                    onVisibleSegment: { visible in
                        guard profileSheetSegment != nil else { return }
                        // The opening segment is the first visible
                        // one; manual changes and push switches move
                        // only the visible segment after that.
                        profileReportSelection = ReportProfileSelection(
                            openedOn: profileReportSelection?.openedOn
                                ?? visible.reportSegment,
                            visible: visible.reportSegment
                        )
                    }
                )
                    .presentationDetents([.large])
            }
            .sheet(isPresented: $isSettingsPresented, onDismiss: {
                showPermissions = false
                onSheetDismissed()
            }) {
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
                    onReportProblem: onReportProblem,
                    showPermissions: showPermissions
                )
                    .presentationDetents([.large])
            }
            .environment(\.openApprovalPermissions, {
                showPermissions = true
                if profileSheetSegment == nil {
                    isSettingsPresented = true
                } else {
                    profileSheetSegment = nil
                }
            })
    }
}
