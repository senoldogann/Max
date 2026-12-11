import MaxKit
import SwiftUI

/// The two sheets of the iOS root, kept out of `IOSRootView`: the profile,
/// which opens on the segment it was asked for, and the settings sheet with
/// its unpair path. Both get the root's way back for an unavailable
/// connection; `unavailableButton` takes what closes the sheet first.
struct IOSRootSheets: ViewModifier {
    let avatarState: AvatarState
    let connection: IOSConnection
    let chatSession: ChatSession?
    @Binding var profileSheetSegment: ProfileSegmentedBar.Segment?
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
            .sheet(item: $profileSheetSegment, onDismiss: onSheetDismissed) { segment in
                ProfileSheet(
                    avatarState: avatarState,
                    connection: connection,
                    chatSession: chatSession,
                    initialSegment: segment,
                    onOpenConversation: onOpenConversation,
                    unavailableButton: unavailableButton { profileSheetSegment = nil }
                )
                    .presentationDetents([.large])
            }
            .sheet(isPresented: $isSettingsPresented, onDismiss: onSheetDismissed) {
                SettingsSheet(
                    connection: connection,
                    onUnpaired: {
                        isSettingsPresented = false
                        chatSession?.stopWatching()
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
