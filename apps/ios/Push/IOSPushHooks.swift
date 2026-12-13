import MaxKit
import SwiftUI

/// The push side of the iOS root, next to `IOSDiagnosticsHooks`: it connects
/// first, then registers for pushes, and opens the screen a tapped
/// notification asks for.
struct IOSPushHooks: ViewModifier {
    let push: PushRegistrar
    /// Runs before registration, so the sessions and the token exist first.
    let onStart: () async -> Void
    /// The paired client once `onStart` has run. Read here, not passed in,
    /// because connecting can change the connection after the body is built.
    let connectedClient: () -> MaxClient?
    /// Opens the screen the tap asked for. The flag is whether this is
    /// the cold-launch tap taken after `onStart`: its version gate has
    /// already run, so a 426 notice opens Approvals directly instead
    /// of reconnecting again (task 390 round 2).
    let onDestination: (PushDestination, Bool) -> Void

    func body(content: Content) -> some View {
        content
            .task {
                await onStart()
                if let client = connectedClient() {
                    await push.start(
                        client: client,
                        isPaired: (try? PairedDeviceStore.load()) != nil
                    )
                }
                open(coldLaunch: true)
            }
            .onChange(of: push.navigationCount) { _, _ in open(coldLaunch: false) }
    }

    /// Takes the tap that is waiting, if any. A tap that arrives before this
    /// runs stays queued in the registrar, so a cold launch still lands on it.
    private func open(coldLaunch: Bool) {
        guard let destination = push.consumeDestination() else { return }
        onDestination(destination, coldLaunch)
    }
}
