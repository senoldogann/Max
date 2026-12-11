import MaxKit
import SwiftUI

/// Chooses between pairing and the app. An unpaired iPhone sees only the
/// pairing screen; pairing or unpairing swaps the whole tree, so the root
/// view always starts its sessions from a fresh connection.
///
/// A shake on the pairing screen opens the problem report here: an
/// unpaired iPhone has no engine to report to, so the report queues
/// in the outbox and flushes once pairing gives the root a usable
/// connection. Paired, the root view receives the shake instead,
/// with the connection and screen the report needs.
struct IOSAppRoot: View {
    @State private var connection: IOSConnection
    /// Push registration and notification taps, owned by the app delegate.
    let push: PushRegistrar
    /// Problem reports while unpaired; the outbox behind it is the
    /// one the root view's center flushes after pairing.
    @State private var reportCenter = IOSReportCenter(defaults: .standard)

    init(connection: IOSConnection, push: PushRegistrar) {
        self.push = push
        _connection = State(initialValue: connection)
    }

    var body: some View {
        Group {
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
        .onReceive(NotificationCenter.default.publisher(for: .maxShakeToReport)) {
            openPairingReport(screenshotJPEG: $0.object as? Data)
        }
        .sheet(item: reportCenter.presentationBinding) { presentation in
            IOSReportSheetView(center: reportCenter, presentation: presentation)
        }
    }

    /// A shake while unpaired: the report queues with no client.
    /// Paired, this does nothing and the root view's own receiver
    /// opens the sheet.
    private func openPairingReport(screenshotJPEG: Data?) {
        guard case .unpaired = connection,
            let presentation = reportCenter.makePresentation(
                screenshotJPEG: screenshotJPEG,
                context: IOSReportContext(
                    root: .unavailable, chat: nil, client: nil,
                    versionsMatch: false, screen: "pairing",
                    conversationID: nil
                )
            )
        else {
            return
        }
        reportCenter.presentation = presentation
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
