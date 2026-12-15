import MaxKit
import Observation
import SwiftUI

/// What the separate live viewer window shows: the shared streams and the
/// chat session behind them, handed over by the inspector's "Expand" (or a
/// double click on its picture). Owned by the app, like the report center,
/// so the window scene can read it whichever window is key; the models are
/// the inspector's own, refcounted by every view that shows them, so
/// closing the viewer never stops the panel behind it.
@MainActor
@Observable
final class LiveViewerWindowState {
    static let windowID = "live-viewer"

    private(set) var browser: LiveViewModel?
    private(set) var desktop: DesktopLiveViewModel?
    private(set) var chatSession: ChatSession?
    private(set) var choice: LiveStreamChoice = .browser

    /// Points the window at the inspector's streams, opening on the stream
    /// the owner was watching there.
    func present(
        browser: LiveViewModel, desktop: DesktopLiveViewModel,
        chatSession: ChatSession, choice: LiveStreamChoice
    ) {
        self.browser = browser
        self.desktop = desktop
        self.chatSession = chatSession
        self.choice = choice
    }
}

/// The viewer window's content: the full live viewer without a close
/// button of its own (the traffic lights close it), or a quiet line before
/// the inspector has handed it a stream.
struct LiveViewerWindowView: View {
    let state: LiveViewerWindowState

    var body: some View {
        if let browser = state.browser, let desktop = state.desktop {
            LiveViewerSheet(
                browser: browser,
                desktop: desktop,
                choice: state.choice,
                showsCloseButton: false,
                pendingSecret: state.chatSession?.transcript.pendingSecretRequest,
                onSaveSecret: { id, value in
                    Task { await state.chatSession?.saveSecret(id: id, value: value) }
                },
                onCancelSecret: { id in
                    Task { await state.chatSession?.cancelSecret(id: id) }
                }
            )
            .background(MaxTheme.ColorToken.background.color)
        } else {
            MaxTheme.text("Open the live view from the inspector.", style: .body)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(MaxTheme.ColorToken.background.color)
        }
    }
}
