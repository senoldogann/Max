import MaxKit
import SwiftUI

/// What the root shows without a connection, and the way back: "Pair again"
/// when maxd rejected the token, "Try again" for any other failure.
extension IOSRootView {
    /// Why there is no connection, with its way back.
    var unavailableView: some View {
        IOSUnavailableView(
            title: connection.unavailableTitle,
            reason: connection.unavailableReason ?? "",
            button: unavailableButton(for: connection.unavailableAction, dismissSheet: {})
        )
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
                title: "Pair again", perform: { pairAgain(dismissSheet: dismissSheet) }
            )
        case .tryAgain:
            return IOSUnavailableButton(
                title: "Try again",
                perform: { Task { await reconnect(trigger: .engineBack) } }
            )
        case nil:
            return nil
        }
    }

    /// Clears the dead pairing and hands the app back to the pairing
    /// screen. No confirmation: the token is already rejected. If the
    /// Keychain refuses, the screen shows why and keeps the button, so the
    /// owner can try again; from a sheet the sheet stays open and shows the
    /// error instead of closing.
    func pairAgain(dismissSheet: @escaping () -> Void) {
        do {
            try PairedDeviceStore.clear()
        } catch {
            if case .unavailable(_, let transition) = connection {
                connection = .unavailable(ownerFacingErrorText(for: error), transition)
            }
            return
        }
        dismissSheet()
        onUnpaired()
    }
}
