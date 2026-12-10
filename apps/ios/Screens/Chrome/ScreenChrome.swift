import SwiftUI
import MaxKit

/// The main chrome of every iPhone screen: menu on the left, avatar and name pill in the center,
/// a context button on the right, and content that scrolls under a blurred top bar.
struct ScreenChrome<Content: View>: View {

    /// Room kept above the content for the top bar, at the 80 pt avatar size.
    private static var topInset: CGFloat { MaxTheme.Spacing.avatarSize + 32 }

    var contextIcon: MaxIcon = .more
    var contextLabel: String = "Open the profile"
    var onMenu: () -> Void = {}
    var onContext: () -> Void = {}
    @ViewBuilder var content: Content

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
            topBar
        }
    }

    private var topBar: some View {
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
            MaxAvatar()
            namePill
        }
    }

    private var namePill: some View {
        HStack(spacing: 6) {
            MaxTheme.text("Max", style: .namePill)
            Circle()
                .fill(MaxTheme.ColorToken.statusGreen.color)
                .frame(width: 6, height: 6)
                .accessibilityHidden(true)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 5)
        .background(MaxTheme.ColorToken.surface.color, in: Capsule())
        .overlay {
            Capsule().strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Max, connected")
    }
}
