import SwiftUI
import MaxKit

/// The main chrome of every iPhone screen: menu on the left, avatar and name pill in the center,
/// a context button on the right, and content that scrolls under a blurred top bar.
struct ScreenChrome<Content: View>: View {

    /// Room kept above the content for the top bar, at the 80 pt avatar size.
    private static var topInset: CGFloat { MaxTheme.Spacing.avatarSize + 32 }

    let avatarState: AvatarState
    let contextIcon: MaxIcon
    let contextLabel: String
    let onMenu: () -> Void
    let onContext: () -> Void
    @ViewBuilder let content: Content

    var body: some View {
        ZStack(alignment: .top) {
            MaxTheme.ColorToken.background.color
                .ignoresSafeArea()
            ScrollView {
                VStack(alignment: .leading, spacing: MaxTheme.Spacing.sectionGap) {
                    content
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                .padding(.top, Self.topInset)
                .padding(.bottom, MaxTheme.Spacing.sectionGap)
            }
            .scrollIndicators(.hidden)
            ScreenTopBar(
                avatarState: avatarState,
                contextIcon: contextIcon,
                contextLabel: contextLabel,
                onMenu: onMenu,
                onContext: onContext
            )
        }
    }
}

/// The same chrome over content that scrolls itself, like the real chat and
/// goals screens: the top bar stays above it instead of floating over it, so
/// the content's own scroll view is never nested in another one.
struct ScreenColumnChrome<Content: View>: View {

    let avatarState: AvatarState
    let contextIcon: MaxIcon
    let contextLabel: String
    let onMenu: () -> Void
    let onContext: () -> Void
    @ViewBuilder let content: Content

    var body: some View {
        VStack(spacing: 0) {
            ScreenTopBar(
                avatarState: avatarState,
                contextIcon: contextIcon,
                contextLabel: contextLabel,
                onMenu: onMenu,
                onContext: onContext
            )
            content
        }
        .background(MaxTheme.ColorToken.background.color)
    }
}

/// Menu on the left, avatar and name pill in the center, a context button on
/// the right, over a blurred bar.
struct ScreenTopBar: View {

    let avatarState: AvatarState
    let contextIcon: MaxIcon
    let contextLabel: String
    let onMenu: () -> Void
    let onContext: () -> Void

    var body: some View {
        HStack(alignment: .top) {
            CircleIconButton(icon: .menu, label: "Open the menu", action: onMenu)
            Spacer(minLength: 8)
            identity
            Spacer(minLength: 8)
            CircleIconButton(
                icon: contextIcon,
                label: contextLabel,
                action: onContext
            )
        }
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .padding(.bottom, 8)
        .background(.ultraThinMaterial, ignoresSafeAreaEdges: .top)
    }

    private var identity: some View {
        VStack(spacing: -MaxTheme.Spacing.namePillOverlap) {
            // Reactions are dropped until the iOS app has a client that queues them.
            AvatarView(state: avatarState, size: MaxTheme.Spacing.avatarSize) { _ in }
            namePill
        }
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
        .accessibilityHidden(true)
    }
}
