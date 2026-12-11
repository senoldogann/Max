import SwiftUI
import MaxKit

/// The main chrome of every iPhone screen: the menu circle on the left, the avatar with its
/// name pill in the center, and the context circle on the right.
///
/// The chrome is a tight top safe-area inset, never a toolbar band. The system toolbar clips
/// the 80 pt avatar to its own bar height and draws its glass capsule behind the circles, which
/// gives them a second ring. The inset keeps the whole avatar below the status bar, above the
/// scrolling content.
///
/// The chrome has no background of its own: the content scrolls under it, and each screen
/// softens its top edge (`scrollEdgeEffectStyle(.soft, for: .top)`), so rows fade instead of
/// cutting off under the chrome. The circles and the name pill keep their opaque `surface`
/// fills, so they stay legible over any content, in light and dark.
/// See `docs/design.md`, "Main chrome".
struct MainScreenChrome: ViewModifier {

    let avatarState: AvatarState
    /// What Max is doing, under the name pill; nil when there is nothing to say.
    let statusLine: ChatStatusLine?
    let contextIcon: MaxIcon
    let contextLabel: String
    let onMenu: () -> Void
    let onContext: () -> Void

    func body(content: Content) -> some View {
        content
            .safeAreaInset(edge: .top, spacing: 0) {
                chrome
            }
            // The empty navigation bar would add a band above the chrome.
            .toolbar(.hidden, for: .navigationBar)
    }

    private var chrome: some View {
        ZStack(alignment: .top) {
            HStack(spacing: 0) {
                CircleIconButton(
                    icon: .menu,
                    label: String(localized: "Open the menu"),
                    diameter: MaxTheme.Spacing.chromeButtonSize,
                    action: onMenu
                )
                Spacer(minLength: MaxTheme.Spacing.screenMargin)
                CircleIconButton(
                    icon: contextIcon,
                    label: contextLabel,
                    diameter: MaxTheme.Spacing.chromeButtonSize,
                    action: onContext
                )
            }
            TopBarIdentity(avatarState: avatarState, statusLine: statusLine)
        }
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .padding(.top, MaxTheme.Spacing.chromeTopPadding)
        .padding(.bottom, MaxTheme.Spacing.chromeBottomPadding)
    }
}

extension View {
    /// Puts the main chrome on a screen that sits in a `NavigationStack`.
    func mainScreenChrome(
        avatarState: AvatarState,
        statusLine: ChatStatusLine? = nil,
        contextIcon: MaxIcon,
        contextLabel: String,
        onMenu: @escaping () -> Void,
        onContext: @escaping () -> Void
    ) -> some View {
        modifier(
            MainScreenChrome(
                avatarState: avatarState,
                statusLine: statusLine,
                contextIcon: contextIcon,
                contextLabel: contextLabel,
                onMenu: onMenu,
                onContext: onContext
            )
        )
    }
}

/// The header avatar (80 pt by default) and the name pill that overlaps its bottom edge by 12 pt.
///
/// The stack is fixed to its ideal size, so the pill never shrinks and the name never cuts.
struct TopBarIdentity: View {

    let avatarState: AvatarState
    let statusLine: ChatStatusLine?
    @Environment(AppearanceSettingsStore.self) private var appearance: AppearanceSettingsStore?

    var body: some View {
        VStack(spacing: 0) {
            VStack(spacing: -MaxTheme.Spacing.namePillOverlap) {
                // Reactions are dropped until the iOS app has a client that queues them.
                // The size and disc come from Appearance settings.
                AvatarView(
                    state: avatarState,
                    size: appearance.tokens.avatarDiameter,
                    background: appearance.tokens.avatarBackground.map { Color(pair: $0) }
                ) { _ in }
                namePill
            }
            if let statusLine {
                statusText(statusLine)
                    .padding(.top, 6)
            }
        }
        .fixedSize()
        .accessibilityElement(children: .combine)
        .accessibilityLabel(Text(identityLabel))
    }

    /// VoiceOver reads the name with the status line, so an approval the
    /// owner cannot see is still announced.
    private var identityLabel: String {
        if let statusLine { return "Max, \(statusLine.text)" }
        return "Max"
    }

    /// The status line under the name pill: what Max is doing, in the
    /// approval accent while the run waits on the owner.
    ///
    /// The chrome is see-through and the transcript scrolls under it, so the
    /// line sits in its own capsule like the name pill; bare text would land
    /// on top of a bubble or the live browser frame and stop being readable.
    private func statusText(_ line: ChatStatusLine) -> some View {
        MaxTheme.verbatim(
            line.text, style: .caption,
            color: line.needsApproval ? AvatarState.askRisky.accent : .textSecondary
        )
        .lineLimit(1)
        .padding(.horizontal, 10)
        .padding(.vertical, 4)
        .background(MaxTheme.ColorToken.surface.color, in: Capsule())
        .overlay {
            Capsule().strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
        }
    }

    private var namePill: some View {
        HStack(spacing: 6) {
            MaxTheme.text("Max", style: .namePill)
                .lineLimit(1)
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
