import MaxKit
import SwiftUI

/// The share drain's triggers on the Mac window (task 444): a share kept
/// while away sends on activation, a current-chat share waits for a chat to
/// open, and a sent share refreshes the open chat and the chat list.
/// Kept out of `MacRootView.body` so its modifier chain stays cheap to
/// type-check.
struct MacShareDrainHooks: ViewModifier {
    let shareDrain: ShareDrainCoordinator
    let connection: MacConnection
    let scenePhase: ScenePhase
    let reloadSideChats: @MainActor () async -> Void

    func body(content: Content) -> some View {
        content
            .onChange(of: scenePhase) { _, phase in
                if phase == .active { activate() }
            }
            .onChange(of: connection.session?.openConversationID) { _, id in
                if id != nil { Task { await shareDrain.drain() } }
            }
            .onChange(of: shareDrain.sentRevision) { _, _ in
                connection.session?.refreshOpenChat()
                Task { await reloadSideChats() }
            }
    }

    /// The active window owns the drain: rebind to its client and chat
    /// before draining.
    private func activate() {
        if case .ready(let session, _, _, _, let client) = connection {
            shareDrain.bind(client: client, currentChat: { [weak session] in
                session?.openConversationID
            })
        }
        Task { await shareDrain.drain() }
    }
}
