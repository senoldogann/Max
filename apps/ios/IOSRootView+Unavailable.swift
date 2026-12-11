import MaxKit
import SwiftUI

/// What the root shows without a connection, and the way back: "Pair again"
/// when maxd rejected the token, "Try again" for any other failure.
extension IOSRootView {
    /// Why there is no connection, with its way back.
    var unavailableView: some View {
        IOSUnavailableView(
            reason: connection.unavailableReason ?? "",
            button: unavailableButton(for: connection.unavailableAction)
        )
    }

    func unavailableButton(for action: UnavailableAction?) -> IOSUnavailableButton? {
        switch action {
        case .pairAgain:
            return IOSUnavailableButton(title: "Pair again", perform: { pairAgain() })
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
    /// owner can try again.
    func pairAgain() {
        do {
            try PairedDeviceStore.clear()
        } catch {
            if case .unavailable(_, let transition) = connection {
                connection = .unavailable(error.localizedDescription, transition)
            }
            return
        }
        onUnpaired()
    }
}
