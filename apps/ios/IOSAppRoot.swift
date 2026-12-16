import MaxKit
import SwiftUI
import os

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
    @State private var pendingPairing: PairedCredentials?
    /// The sessions the connection runs, built with it and handed to the
    /// root view, so re-creating that view builds none.
    @State private var sessions: IOSSessions
    /// Push registration and notification taps, owned by the app delegate.
    let push: PushRegistrar
    /// Problem reports while unpaired; the outbox behind it is the
    /// one the root view's center flushes after pairing.
    @State private var reportCenter = IOSReportCenter(defaults: .standard)
    /// The app's one share drain (task 444), owned here so pairing
    /// swaps never build a second one over the same inbox.
    @State private var shareDrain = ShareDrainCoordinator()

    init(launch: IOSLaunch, push: PushRegistrar) {
        self.push = push
        _connection = State(initialValue: launch.connection)
        _sessions = State(initialValue: launch.sessions)
    }

    var body: some View {
        Group {
            if case .unpaired = connection {
                PairingScreen(waitingFor: pendingPairing, onPaired: { client, token in connect(client, token) })
            } else {
                IOSRootView(
                    connection: $connection,
                    sessions: $sessions,
                    onUnpaired: { unpaired() },
                    onWaitingForPairing: { resumePairing($0) },
                    push: push,
                    shareDrain: shareDrain
                )
            }
        }
        .onReceive(NotificationCenter.default.publisher(for: .maxShakeToReport)) {
            openPairingReport(screenshotJPEG: $0.object as? Data)
        }
        .sheet(item: reportCenter.presentationBinding) { presentation in
            IOSReportSheetView(center: reportCenter, presentation: presentation)
        }
        .reportToast(reportCenter.toast, anchor: nil)
    }

    /// A shake while unpaired: the report queues with no client.
    /// Paired, this does nothing and the root view's own receiver
    /// opens the sheet.
    private func openPairingReport(screenshotJPEG: Data?) {
        guard case .unpaired = connection,
            let presentation = reportCenter.makePresentation(
                screenshotJPEG: screenshotJPEG,
                context: IOSReportContext(
                    root: .unavailable, chat: nil, screen: "pairing",
                    conversationID: nil
                )
            )
        else {
            return
        }
        reportCenter.presentation = presentation
    }

    /// Pairing finished: the new client is the connection, so the root view
    /// rebuilds its sessions from it and registers for pushes. Anything an
    /// earlier pairing left on this device goes first, as from an install
    /// that unpaired before unpairing deleted it.
    private func connect(_ client: MaxClient, _ token: String) {
        pendingPairing = nil
        push.clearQueuedDecisions()
        forgetChatHistory()
        sessions = .make(client: client, retainingChat: nil)
        connection = .connected(client, token)
    }

    /// This iPhone unpaired itself — directly, or through the owner
    /// erase, which unpairs it: no more pushes through the revoked
    /// token, the old Mac's chat is deleted from this device, and the
    /// pairing screen comes back. The root view has already stopped its
    /// chat, so no late write brings the files back. The share inbox
    /// clears too (task 673), so the next pairing never sees or sends
    /// this one's shares; a drain trigger after re-pairing waits for
    /// the clear.
    private func unpaired() {
        pendingPairing = nil
        push.stop()
        forgetChatHistory()
        sessions = .none
        reportCenter.connectionLost()
        Task { await shareDrain.clearInbox() }
        connection = .unpaired
    }

    /// The stored credential is still pending. Show its wait, but keep
    /// none of the sessions or push registration from the app screen.
    private func resumePairing(_ credentials: PairedCredentials) {
        push.stop()
        pendingPairing = credentials
        sessions = .none
        reportCenter.connectionLost()
        shareDrain.unbind()
        connection = .unpaired
    }

    /// Deletes the chat cache and the pending-message journal. A failure is
    /// logged and does not keep the iPhone paired: the cache is scoped to
    /// its pairing, so another pairing never shows what is left.
    private func forgetChatHistory() {
        guard let store = ChatCacheStore.inCachesDirectory() else { return }
        do {
            try store.removeAll()
        } catch {
            appRootLogger.error(
                "deleting the chat history failed: \(error.localizedDescription, privacy: .public)"
            )
        }
    }
}

private let appRootLogger = Logger(subsystem: "dev.senoldogan.max", category: "Pairing")
