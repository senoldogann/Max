import MaxKit
import SwiftUI
import os

/// The push side of the iOS root, next to `IOSDiagnosticsHooks`: it connects
/// first, then opens the screen a tapped notification asks for. Push
/// registration itself starts from every usable connection
/// (`IOSRootView.startPush(client:)`), not only the first.
struct IOSPushHooks: ViewModifier {
    let push: PushRegistrar
    /// Runs before the first tap is opened, so the sessions exist first.
    let onStart: () async -> Void
    /// Opens the screen the tap asked for: approvals, a chat or activity.
    let onDestination: (PushDestination) -> Void

    func body(content: Content) -> some View {
        content
            .task {
                await onStart()
                open()
            }
            .onChange(of: push.navigationCount) { _, _ in open() }
    }

    /// Takes the tap that is waiting, if any. A tap that arrives before this
    /// runs stays queued in the registrar, so a cold launch still lands on it.
    private func open() {
        guard let destination = push.consumeDestination() else { return }
        onDestination(destination)
    }
}

private let pushStartLogger = Logger(subsystem: "dev.senoldogan.max", category: "Push")

extension IOSRootView {
    /// Hands a usable connection to the push registrar, on launch and on
    /// every reconnect, so a token iOS issued while maxd was away is sent
    /// once it is back. Whether this iPhone is paired comes from the
    /// Keychain; a Keychain error is not "unpaired": it is logged and this
    /// connection starts no push, and the next usable connection tries again.
    /// What the engine reported about this Mac's pushes rides along, so the
    /// row can say they are off instead of asking for a permission Max
    /// cannot use.
    func startPush(client: MaxClient) async {
        let isPaired: Bool
        do {
            isPaired = try PairedDeviceStore.load() != nil
        } catch {
            pushStartLogger.error(
                "push start skipped, the pairing could not be read: \(error.localizedDescription, privacy: .public)"
            )
            return
        }
        await push.start(
            client: client,
            isPaired: isPaired,
            pushAvailable: chatSession?.enginePushAvailable
        )
    }
}
