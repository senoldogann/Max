import MaxKit
import SwiftUI

/// When the Mac drains kept shares (task 444). A share kept while away
/// sends on activation; a current-chat share waits for a chat to open;
/// a sent share refreshes the open chat and the chat list.
///
/// A modifier of its own, with plain values in, so `MacRootView.body`
/// stays small enough for the compiler to type-check.
struct MacShareDrainHooks: ViewModifier {
    let drain: ShareDrainCoordinator
    let scenePhase: ScenePhase
    let openChatID: String?
    /// Rebinds the drain to the active window's client and chat.
    let rebind: @MainActor () -> Void
    /// Refreshes the open chat and the chat list after a share sent.
    let didSend: @MainActor () -> Void

    func body(content: Content) -> some View {
        content
            .onChange(of: scenePhase) { _, phase in
                guard phase == .active else { return }
                // The active window owns the drain: rebind before draining.
                rebind()
                Task { await drain.drain() }
            }
            .onChange(of: openChatID) { _, id in
                if id != nil { Task { await drain.drain() } }
            }
            .onChange(of: drain.sentRevision) { _, _ in didSend() }
    }
}
