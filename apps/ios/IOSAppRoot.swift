import MaxKit
import SwiftUI

/// Chooses between pairing and the app. An unpaired iPhone sees only the
/// pairing screen; pairing or unpairing swaps the whole tree, so the root
/// view always starts its sessions from a fresh connection.
struct IOSAppRoot: View {
    @State private var connection: IOSConnection

    init(connection: IOSConnection) {
        _connection = State(initialValue: connection)
    }

    var body: some View {
        if case .unpaired = connection {
            PairingScreen(onPaired: { client, token in connection = .connected(client, token) })
        } else {
            IOSRootView(connection: connection, onUnpaired: { connection = .unpaired })
        }
    }
}
