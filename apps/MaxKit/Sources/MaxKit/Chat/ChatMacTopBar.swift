import SwiftUI

#if os(macOS)
    /// The Mac chat column's clear top bar (task 682), carrying the
    /// mascot at its centre at the size chosen in Appearance settings
    /// (task 854) — the iPhone header's place — while the inspector
    /// is closed. While the inspector is open the mascot sits in its
    /// header (task 897) and the bar keeps only the pills' height,
    /// so the transcript is never covered and no empty band stands
    /// where the mascot was. The mascot is a picture, not a control,
    /// and the shared `AvatarView` is the one player for the state.
    struct ChatMacTopBar: ViewModifier {
        let session: ChatSession
        /// Where the large mascot is; the bar reserves the mascot's
        /// height only while it is in the chat (the empty chat's
        /// middle or this bar's centre).
        let placement: ChatMascotPlacement?
        @Environment(AppearanceSettingsStore.self) private var appearance: AppearanceSettingsStore?

        /// The bar's height: the pills' 48 pt, or the chosen mascot
        /// size when that is larger (56 to 112 pt) and the mascot is
        /// in the chat.
        private var barHeight: CGFloat {
            guard placement == .chatHeader || placement == .emptyChat else {
                return 48
            }
            return max(48, appearance.tokens.avatarDiameter)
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
                    if placement == .chatHeader {
                        ChatHeaderMascot(session: session)
                            .transition(.opacity)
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
