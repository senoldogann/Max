import MaxKit
import SwiftUI

/// The views and hooks of the Mac root that follow the chat's run.
///
/// Each one reads the transcript in its own body, so a run moving on
/// redraws only it, never `MacRootView`, the sidebar list or the detail
/// column.

/// The sidebar's name pill and the run's status line, read from the session
/// here so a run moving on redraws only this view. The mascot itself shows
/// in the chat column and the inspector (`MacMascot`), not here.
struct MacSidebarLiveIdentity: View {
    let session: ChatSession?

    var body: some View {
        MacSidebarIdentity(
            avatarState: session?.avatarState ?? .sleeping, statusLine: statusLine,
            onCaptionTap: session.map { session in { session.scrollToPendingCard() } }
        )
    }

    /// The chat run's status line, under the name pill for now: the Mac
    /// redesign will place it for good once the owner approves it.
    private var statusLine: ChatStatusLine? {
        guard let session else { return nil }
        return chatStatusLine(
            for: session.transcript, pendingCardVisible: session.pendingCardVisible,
            locale: .current
        )
    }
}

/// Calls `onFinished` when the chat's run ends (or its chat was left).
struct ChatRunFinishedHook: ViewModifier {
    let session: ChatSession?
    let onFinished: () -> Void

    func body(content: Content) -> some View {
        content.onChange(of: session?.transcript.isRunning) { wasRunning, isRunning in
            if wasRunning == true && isRunning == false {
                onFinished()
            }
        }
    }
}
