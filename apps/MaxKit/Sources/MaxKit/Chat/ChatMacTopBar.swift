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
            content.safeAreaBar(edge: .top, spacing: 0) {
                ZStack {
                    Color.clear.frame(height: 48)
                    if showsMascot {
                        ChatHeaderMascot(session: session)
                    }
                }
                .frame(maxWidth: .infinity)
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
