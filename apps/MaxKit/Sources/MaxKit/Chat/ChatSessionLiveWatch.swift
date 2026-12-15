import Foundation

/// Watching the run live (task 579): the desktop model, the live card's
/// visibility and the chrome's watch button. Split out of
/// `ChatSession.swift` for the 400-line rule.
extension ChatSession {
    /// The shared desktop stream model, creating it on first use. Nil when
    /// the client has no live URL. The model lives with the session, so a
    /// new session after a reconnect never reuses a model bound to the old
    /// token.
    public func makeLiveDesktopModel() async -> DesktopLiveViewModel? {
        if let liveDesktopModel { return liveDesktopModel }
        guard let model = await client.makeDesktopLiveView() else { return nil }
        liveDesktopModel = model
        return model
    }

    /// The chat screen reports the live card entering or leaving the
    /// viewport, the way it reports a pending card.
    public func liveCardVisibilityChanged(visible: Bool) {
        liveCardVisible = visible
    }

    /// The chrome's watch button was tapped: the chat screen opens the
    /// full viewer on the run's live picture.
    public func requestLiveViewer() {
        liveViewerRequests += 1
    }
}
