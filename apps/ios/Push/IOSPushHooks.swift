import MaxKit
import SwiftUI
import os

/// The push side of the iOS root, next to `IOSDiagnosticsHooks`: it connects
/// first, then opens the screen a tapped notification asks for. Push
/// registration itself starts from every usable connection
/// (`IOSRootView.startPush(client:)`), not only the first.
struct IOSPushHooks: ViewModifier {
    let push: PushRegistrar
    /// The first connect. It runs before a tap opens a screen directly,
    /// so the sessions exist first; the update notice's tap is the one
    /// exception, handed over while it runs so it can wait its turn.
    let onStart: () async -> Void
    /// Opens the screen the tap asked for: approvals, a chat or activity.
    /// The root decides from its own state whether a connect is still
    /// running, so a tap is handed over the same way whenever it comes.
    let onDestination: (PushDestination) -> Void
    /// Whether `onStart` has ended: only then are the sessions ready for
    /// a tap that opens a screen directly.
    @State private var hasStarted = false
    @Environment(\.scenePhase) private var scenePhase

    func body(content: Content) -> some View {
        content
            .task {
                await onStart()
                hasStarted = true
                open()
            }
            .onChange(of: push.navigationCount, initial: true) { _, _ in open() }
            // Replies typed on notifications while the Mac was out of reach
            // go out when Max comes to the front, even if the connection
            // never dropped and so no reconnect runs `start` (task 461).
            .onChange(of: scenePhase) { _, phase in
                if phase == .active { push.drainQueuedReplies() }
            }
    }

    /// Takes the tap that is waiting, if any: the one place a tap is handed
    /// over. A tap that arrives before the view appears stays queued in the
    /// registrar, and `initial: true` takes it when the view appears, so a
    /// cold launch still lands on it. Before `onStart` ends only the
    /// update notice's tap is handed over, so it can wait its turn behind
    /// the running connect; every other tap waits in the registrar until
    /// the sessions exist, and the `.task` above takes it then.
    private func open() {
        guard let waiting = push.waitingDestination,
            hasStarted || waiting == .approvalsAfterVersionGate,
            let destination = push.consumeDestination()
        else { return }
        onDestination(destination)
    }
}

private let pushStartLogger = Logger(subsystem: "dev.senoldogan.max", category: "Push")

extension IOSRootView {
    var activePushAvailability: PushAvailability {
        guard connection.client != nil, !isLeavingPairing else { return .unverified }
        return chatSession?.pushAvailability ?? .unverified
    }

    func requestCurrentPushPermission() async {
        guard let client = connection.client else { return }
        await push.requestPermission(client: client, availability: activePushAvailability)
    }

    /// Hands a usable connection to the push registrar, on launch and on
    /// every reconnect, so a token iOS issued while maxd was away is sent
    /// once it is back. Whether this iPhone is paired comes from the
    /// Keychain; a Keychain error is not "unpaired": it is logged and this
    /// connection starts no push, and the next usable connection tries again.
    /// What the engine reported about this Mac's pushes rides along, so the
    /// row can say they are unavailable instead of asking for a permission Max
    /// cannot use.
    func startPush(client: MaxClient) async {
        guard connection.client === client, !isLeavingPairing else { return }
        let isPaired: Bool
        do {
            isPaired = try PairedDeviceStore.load() != nil
        } catch {
            pushStartLogger.error(
                "push start skipped, the pairing could not be read: \(error.localizedDescription, privacy: .public)"
            )
            return
        }
        // The open chat shows the replies still waiting to be sent, and
        // drops those that left, whenever the sender changes them.
        let session = chatSession
        push.replies.onChange = { [weak session] delivered in
            session?.showNotificationReplies(delivered: delivered)
        }
        await push.start(client: client, isPaired: isPaired) { [weak session] in
            guard let session, chatSession === session, connection.client === client else {
                return .unverified
            }
            return activePushAvailability
        }
    }
}
