import MaxKit
import SwiftUI

/// What the root shows without a connection, and the way back: "Pair again"
/// when maxd rejected the token, "Try again" for any other failure.
extension IOSRootView {
    /// Why there is no connection, with its way back, in place of a tab's screen.
    var unavailableView: some View {
        IOSUnavailableView(
            title: connection.unavailableTitle,
            reason: connection.unavailableReason ?? "",
            button: unavailableButton(for: connection.unavailableAction, dismissSheet: {}),
            icon: connection.unavailableIcon
        )
    }

    /// The whole screen once maxd rejected this iPhone's token. Nothing
    /// else can work until it pairs again, so there are no tabs, menu or
    /// profile to lead into the same dead end: only the sleeping avatar,
    /// "Not connected" under its name, and the way back.
    var tokenRejectedScreen: some View {
        VStack(spacing: 0) {
            TopBarIdentity(
                avatarState: .sleeping,
                statusLine: .notConnected,
                onOpen: nil,
                onEditName: nil,
                onCaptionTap: nil
            )
            .padding(.top, MaxTheme.Spacing.chromeTopPadding)
            unavailableView
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .background(MaxTheme.ColorToken.background.color)
    }

    /// The one way back, built here so the main screen and the sheets offer
    /// the same button instead of deciding again. From a sheet, Pair again
    /// closes the sheet first through `dismissSheet`.
    func unavailableButton(
        for action: UnavailableAction?, dismissSheet: @escaping () -> Void
    ) -> IOSUnavailableButton? {
        switch action {
        case .pairAgain:
            return IOSUnavailableButton(
                title: "Pair again", isRunning: false,
                perform: { pairAgain(dismissSheet: dismissSheet) }
            )
        case .tryAgain:
            return IOSUnavailableButton(
                title: "Try again", isRunning: reconnectMachine.isConnecting,
                perform: { Task { await reconnect(trigger: .engineBack) } }
            )
        case nil:
            return nil
        }
    }

    /// Clears the dead pairing and hands the app back to the pairing
    /// screen. No confirmation: the token is already rejected. If the
    /// Keychain refuses, the screen says so in the owner's words and keeps
    /// the button, so the owner can try again; from a sheet the sheet stays
    /// open and shows it instead of closing.
    func pairAgain(dismissSheet: @escaping () -> Void) {
        guard !isLeavingPairing else { return }
        do {
            if let stored = try PairedDeviceStore.load() {
                guard stored == rejectedPairing, try PairedDeviceStore.clear(matching: stored) else {
                    connection = .unavailable(IOSConnection.pairingNotRemovedReason, .unavailableTokenRejected)
                    return
                }
            }
        } catch {
            if case .unavailable(_, let transition) = connection {
                connection = .unavailable(IOSConnection.pairingNotRemovedReason, transition)
            }
            return
        }
        dismissSheet()
        Task { await leavePairing() }
    }
}
