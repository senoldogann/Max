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
    /// Opens the screen the tap asked for. The root decides from its own
    /// state whether a connect is still running, so a tap is handed over
    /// the same way whenever it comes.
    let onDestination: (PushDestination) -> Void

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
            }
            .onChange(of: push.navigationCount, initial: true) { _, _ in open() }
    }

    /// Takes the tap that is waiting, if any: the one place a tap is handed
    /// over. A tap that arrives before the view appears stays queued in the
    /// registrar, and `initial: true` takes it when the view appears, so a
    /// cold launch still lands on it.
    private func open() {
        guard let destination = push.consumeDestination() else { return }
        onDestination(destination)
    }
}
