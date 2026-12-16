import SwiftUI

#if os(macOS)
    /// The Mac chat column's clear top bar (task 682), carrying the
    /// mascot at its centre while the inspector is closed and the chat
    /// has messages (task 795) — the iPhone header's place. The bar
    /// keeps the pills' height in both states, so toggling the panel
    /// never moves the transcript; the mascot, capped at the rail's
    /// size, is a picture, not a control, and the shared `AvatarView`
    /// is the one player for the state.
    struct ChatMacTopBar: ViewModifier {
        let session: ChatSession
        let showsMascot: Bool

        func body(content: Content) -> some View {
            content
                // The bar holds only clear space: its container clips
                // whatever draws past it, and the mascot (up to 56 pt,
                // with jumps and sparkles past its square) is taller
                // than the 48 pt bar. Like the iPhone's `TopChromeBar`,
                // the mascot draws in an overlay at the same place,
                // where nothing clips it.
                .safeAreaBar(edge: .top, spacing: 0) {
                    Color.clear
                        .frame(height: 48)
                        .frame(maxWidth: .infinity)
                        .allowsHitTesting(false)
                }
                .overlay(alignment: .top) {
                    if showsMascot {
                        ChatHeaderMascot(session: session)
                            // The pills centre at y=30; the mascot's
                            // 48 pt frame centred in the bar would sit
                            // at y=24, so drop it onto their line.
                            .offset(y: 6)
                    }
                }
        }
    }

    /// The top-centre mascot in its own view, so a run moving on
    /// redraws only it, never the transcript under it.
    private struct ChatHeaderMascot: View {
        let session: ChatSession
        @Environment(AppearanceSettingsStore.self) private var appearance: AppearanceSettingsStore?

        var body: some View {
            AvatarView(
                state: session.avatarState,
                size: min(
                    max(appearance.tokens.avatarDiameter, MaxTheme.Spacing.railAvatarMinSize),
                    MaxTheme.Spacing.railAvatarSize
                ),
                background: appearance.tokens.avatarBackground.map { Color(pair: $0) },
                onReactionFinished: { session.reactionFinished($0) }
            )
            // The bar's height, so the picture centres on the pills
            // and the transcript never moves when it appears.
            .frame(height: 48)
            .allowsHitTesting(false)
            .accessibilityIdentifier(ChatMascotPlacement.chatHeader.accessibilityIdentifier)
        }
    }
#endif
