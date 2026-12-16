import SwiftUI

#if os(macOS)
    /// The Mac chat column's clear top bar (task 682), carrying the
    /// mascot at its centre at the size chosen in Appearance settings
    /// (task 854) — the iPhone header's place, inspector open or
    /// closed. The bar grows to the chosen size and holds it in both
    /// inspector states, so toggling the panel or the mascot changing
    /// state never moves the transcript; the mascot is a picture, not
    /// a control, and the shared `AvatarView` is the one player for
    /// the state.
    struct ChatMacTopBar: ViewModifier {
        let session: ChatSession
        let showsMascot: Bool
        @Environment(AppearanceSettingsStore.self) private var appearance: AppearanceSettingsStore?

        /// The bar's height: the pills' 48 pt, or the chosen mascot
        /// size when that is larger (56 to 112 pt).
        private var barHeight: CGFloat {
            max(48, appearance.tokens.avatarDiameter)
        }

        func body(content: Content) -> some View {
            content
                // The bar holds only clear space: its container clips
                // whatever draws past it, and the mascot's jumps and
                // sparkles draw past its square. Like the iPhone's
                // `TopChromeBar`, the mascot draws in an overlay at
                // the same place, where nothing clips it.
                .safeAreaBar(edge: .top, spacing: 0) {
                    Color.clear
                        .frame(height: barHeight)
                        .frame(maxWidth: .infinity)
                        .allowsHitTesting(false)
                }
                .overlay(alignment: .top) {
                    if showsMascot {
                        ChatHeaderMascot(session: session)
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
                size: appearance.tokens.avatarDiameter,
                background: appearance.tokens.avatarBackground.map { Color(pair: $0) },
                onReactionFinished: { session.reactionFinished($0) }
            )
            .allowsHitTesting(false)
            .accessibilityIdentifier(ChatMascotPlacement.chatHeader.accessibilityIdentifier)
        }
    }
#endif
