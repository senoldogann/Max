import SwiftUI
import MaxKit

/// The main chrome of every iPhone screen: the menu circle on the left, the avatar with its
/// name pill in the center, and the context circle on the right.
///
/// The chrome is toolbar items, never a band. The screen behind it keeps the plain
/// `background`, scrolls under the items, and takes the top blur from the system.
/// See `docs/design.md`, "Main chrome".
struct MainScreenChrome: ViewModifier {

    let avatarState: AvatarState
    let contextIcon: MaxIcon
    let contextLabel: String
    let onMenu: () -> Void
    let onContext: () -> Void

    func body(content: Content) -> some View {
        content
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    CircleIconButton(
                        icon: .menu,
                        label: "Open the menu",
                        diameter: MaxTheme.Spacing.chromeButtonSize,
                        action: onMenu
                    )
                }
                ToolbarItem(placement: .principal) {
                    TopBarIdentity(avatarState: avatarState)
                }
                ToolbarItem(placement: .topBarTrailing) {
                    CircleIconButton(
                        icon: contextIcon,
                        label: contextLabel,
                        diameter: MaxTheme.Spacing.chromeButtonSize,
                        action: onContext
                    )
                }
            }
            .toolbarBackground(.hidden, for: .navigationBar)
    }
}

extension View {
    /// Puts the main chrome on a screen that sits in a `NavigationStack`.
    func mainScreenChrome(
        avatarState: AvatarState,
        contextIcon: MaxIcon,
        contextLabel: String,
        onMenu: @escaping () -> Void,
        onContext: @escaping () -> Void
    ) -> some View {
        modifier(
            MainScreenChrome(
                avatarState: avatarState,
                contextIcon: contextIcon,
                contextLabel: contextLabel,
                onMenu: onMenu,
                onContext: onContext
            )
        )
    }
}

/// The 80 pt avatar and the name pill that overlaps its bottom edge by 12 pt.
struct TopBarIdentity: View {

    let avatarState: AvatarState

    var body: some View {
        VStack(spacing: -MaxTheme.Spacing.namePillOverlap) {
            // Reactions are dropped until the iOS app has a client that queues them.
            AvatarView(state: avatarState, size: MaxTheme.Spacing.avatarSize) { _ in }
            namePill
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Max")
    }

    private var namePill: some View {
        HStack(spacing: 6) {
            MaxTheme.text("Max", style: .namePill)
            // The avatar state's accent, so the dot never claims a connection the app does not have.
            Circle()
                .fill(avatarState.accent.color)
                .frame(width: 6, height: 6)
                .accessibilityHidden(true)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 5)
        .background(MaxTheme.ColorToken.surface.color, in: Capsule())
        .overlay {
            Capsule().strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
        }
    }
}
