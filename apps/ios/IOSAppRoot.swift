import MaxKit
import SwiftUI

/// Chooses between pairing and the app. An unpaired iPhone sees only the
/// pairing screen; pairing or unpairing swaps the whole tree, so the root
/// view always starts its sessions from a fresh connection.
struct IOSAppRoot: View {
    @State private var connection: IOSConnection
    /// Push registration and notification taps, owned by the app delegate.
    let push: PushRegistrar

    init(connection: IOSConnection, push: PushRegistrar) {
        self.push = push
        _connection = State(initialValue: connection)
    }

    var body: some View {
        if case .unpaired = connection {
            PairingScreen(onPaired: { client, token in connect(client, token) })
        } else {
            IOSRootView(
                connection: connection,
                onUnpaired: { unpaired() },
                push: push
            )
        }
    }

    /// Pairing finished: the new client is the connection, so the root view
    /// rebuilds its sessions from it and registers for pushes.
    private func connect(_ client: MaxClient, _ token: String) {
        connection = .connected(client, token)
    }

    /// This iPhone unpaired itself: no more pushes through the revoked
    /// token, and the pairing screen comes back.
    private func unpaired() {
        push.stop()
        connection = .unpaired
    }
}
