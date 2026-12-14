import SwiftUI

/// The chat's live picture: the in-chat card, the floating mini player
/// while the card is scrolled away, and the full viewer both open. Split
/// out of `ChatScreen.swift` for the 400-line rule. The members are
/// internal, not private, because the screen's body and transcript read
/// them from that file.
extension ChatScreen {
    /// The live card as the transcript's last item: the run's browser or
    /// the Mac, whichever it used most recently, while it is still going.
    /// Nothing when the run used neither, or has ended, and nothing while
    /// the Mac inspector shows its live panel: the same picture never
    /// shows twice (decision 3319).
    ///
    /// The card reports whether it is on screen, the way a pending card
    /// does, so the mini player floats only while the card is scrolled
    /// out of view. Half the card in the viewport counts as on screen.
    @ViewBuilder
    var liveCard: some View {
        if !liveViewShownElsewhere {
            switch liveWatchKind(for: session.transcript) {
            case .browser:
                if let model = session.liveBrowserModel,
                    let step = liveBrowserStepText(for: session.transcript, locale: locale)
                {
                    // On the Mac the chat owns the browsing run's stream
                    // (`ChatLiveBrowserOwner`), so the card only draws it.
                    #if os(macOS)
                    LiveBrowserCard(model: model, stepText: step, managesStream: false) {
                        openLiveViewer()
                    }
                    .id(ChatTimelineRow.ID.liveBrowserCard)
                    .modifier(LiveCardVisibility(session: session))
                    #else
                    LiveBrowserCard(model: model, stepText: step) {
                        openLiveViewer()
                    }
                    .id(ChatTimelineRow.ID.liveBrowserCard)
                    .modifier(LiveCardVisibility(session: session))
                    #endif
                }
            case .desktop:
                if let model = session.liveDesktopModel,
                    let step = liveDesktopStepText(for: session.transcript, locale: locale)
                {
                    LiveDesktopCard(model: model, stepText: step) {
                        openLiveViewer()
                    }
                    .id(ChatTimelineRow.ID.liveDesktopCard)
                    .modifier(LiveCardVisibility(session: session))
                }
            case nil:
                EmptyView()
            }
        }
    }

    /// Opens the full viewer on the picture the run offers now. The models
    /// are made when the picture first shows (`composerArea`); making them
    /// here too covers a watch tap that lands before that task, so the
    /// sheet never opens empty. The sheet's views own the streams from
    /// there.
    func openLiveViewer() {
        guard let kind = liveWatchKind(for: session.transcript) else { return }
        liveViewerChoice = kind == .browser ? .browser : .desktop
        Task {
            _ = await session.makeLiveBrowserModel()
            _ = await session.makeLiveDesktopModel()
            showingLiveViewer = true
        }
    }

    /// The mini player over the transcript, iPhone only: the run's live
    /// picture while its card is scrolled out of view and the viewer is
    /// closed. It floats in the safe area above the composer, whose top
    /// edge the composer area reports, so dragging can never park it under
    /// the composer or the keyboard.
    @ViewBuilder
    var liveMiniPlayerOverlay: some View {
        #if os(iOS)
            if showsLiveMiniPlayer(
                kind: liveWatchKind(for: session.transcript),
                cardVisible: session.liveCardVisible,
                viewerOpen: showingLiveViewer
            ), let kind = liveWatchKind(for: session.transcript) {
                GeometryReader { geometry in
                    LiveMiniPlayer(
                        kind: kind,
                        browser: session.liveBrowserModel,
                        desktop: session.liveDesktopModel,
                        caption: liveCaption(for: kind),
                        bounds: miniPlayerBounds(in: geometry),
                        onOpen: openLiveViewer
                    )
                }
            }
        #endif
    }

    /// The mini player's caption: the card's step words for the picture.
    private func liveCaption(for kind: LiveWatchKind) -> String {
        switch kind {
        case .browser:
            return liveBrowserStepText(for: session.transcript, locale: locale) ?? ""
        case .desktop:
            return liveDesktopStepText(for: session.transcript, locale: locale) ?? ""
        }
    }

    #if os(iOS)
        /// The area the mini player may float in, in the overlay's
        /// coordinates: inside the safe area, ending at the composer's top
        /// edge. Before the composer first reports, the bottom safe-area
        /// inset is the floor.
        private func miniPlayerBounds(in geometry: GeometryProxy) -> CGRect {
            let insets = geometry.safeAreaInsets
            let frame = geometry.frame(in: .global)
            let composerTop = composerTopY.isFinite
                ? composerTopY - frame.minY
                : geometry.size.height - insets.bottom
            return CGRect(
                x: insets.leading,
                y: insets.top,
                width: max(0, geometry.size.width - insets.leading - insets.trailing),
                height: max(0, composerTop - insets.top)
            )
        }
    #endif
}

/// Reports the live card entering and leaving the viewport to the session,
/// so the mini player knows when to float. Leaving the lazy stack also
/// reports not visible, for a card scrolled far away between two
/// visibility callbacks.
private struct LiveCardVisibility: ViewModifier {
    let session: ChatSession

    func body(content: Content) -> some View {
        content
            .onScrollVisibilityChange(threshold: 0.5) { visible in
                session.liveCardVisibilityChanged(visible: visible)
            }
            .onDisappear { session.liveCardVisibilityChanged(visible: false) }
    }
}
