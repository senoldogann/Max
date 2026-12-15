import SwiftUI

/// The shared empty, failure and offline states of `docs/design/states.md`,
/// "States": one look for every screen on both platforms, so a failed load
/// never shows up as a red paragraph with a plain-text retry.

/// The one action a state offers, such as "Try again" or "Pair again".
public struct MaxStateAction {
    public let title: LocalizedStringResource
    /// While true the label gives way to a spinner and the button is disabled,
    /// so a slow retry cannot be fired twice.
    public let isRunning: Bool
    public let perform: () -> Void

    public init(title: LocalizedStringResource, isRunning: Bool, perform: @escaping () -> Void) {
        self.title = title
        self.isRunning = isRunning
        self.perform = perform
    }
}

/// What sits above a state's title: the icon in its muted circle, or the
/// mascot in one of its states. The Mac's not-running screen is the one
/// avatar state (the sleeping mascot, task 665); every other state keeps
/// the icon, so the avatar still means "Max itself is asleep".
public enum MaxStateHero: Sendable {
    case icon
    case avatar(AvatarState)
}

/// How a state's action is dressed: the muted capsule of an empty or
/// failed page, or the filled accent pill of a connection screen, where
/// "Try again" is the one way back and must read as the primary action.
public enum MaxStateActionStyle: Sendable {
    case muted
    case filledAccent
}

/// A full-area state: an icon in a muted circle, a short title, one or two
/// sentences, and at most one action. Centered, at most 320 pt wide, and
/// placed `topInset` below whatever sits above it.
public struct MaxStateView: View {
    private enum Message {
        case localized(LocalizedStringResource)
        case verbatim(String)
    }

    private let icon: MaxIcon
    private let title: LocalizedStringResource
    private let message: Message?
    private let action: MaxStateAction?
    private let hero: MaxStateHero
    private let actionStyle: MaxStateActionStyle
    @Environment(\.maxStateFill) private var fill
    @Environment(AppearanceSettingsStore.self) private var appearance: AppearanceSettingsStore?

    /// An empty or informational state whose message comes from a catalog.
    /// With an avatar `hero` the `icon` is not drawn.
    public init(
        icon: MaxIcon, title: LocalizedStringResource, message: LocalizedStringResource,
        action: MaxStateAction?, hero: MaxStateHero = .icon,
        actionStyle: MaxStateActionStyle = .muted
    ) {
        self.icon = icon
        self.title = title
        self.message = .localized(message)
        self.action = action
        self.hero = hero
        self.actionStyle = actionStyle
    }

    /// A failed load: the title names what failed, the message is the
    /// owner-facing sentence from `ownerFacingErrorText(for:)`.
    /// With an avatar `hero` the `icon` is not drawn.
    public init(
        icon: MaxIcon, title: LocalizedStringResource, failure: String, action: MaxStateAction?,
        hero: MaxStateHero = .icon, actionStyle: MaxStateActionStyle = .muted
    ) {
        self.icon = icon
        self.title = title
        self.message = .verbatim(failure)
        self.action = action
        self.hero = hero
        self.actionStyle = actionStyle
    }

    public var body: some View {
        VStack(spacing: 0) {
            heroView
            MaxTheme.text(title, style: .rowTitle)
                .multilineTextAlignment(.center)
                .padding(.top, 16)
            messageText
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 6)
            if let action {
                MaxStateButton(action: action, style: actionStyle)
                    .padding(.top, 20)
            }
        }
        .frame(maxWidth: MaxStateMetrics.textWidth)
        .frame(maxWidth: .infinity)
        .padding(.top, MaxStateMetrics.topInset)
        .accessibilityElement(children: .contain)
    }

    @ViewBuilder
    private var heroView: some View {
        switch hero {
        case .icon:
            icon.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .frame(width: MaxStateMetrics.iconCircle, height: MaxStateMetrics.iconCircle)
                .background(fill.color, in: Circle())
                .accessibilityHidden(true)
        case .avatar(let state):
            AvatarView(
                state: state, size: MaxStateMetrics.avatarSize,
                background: appearance.tokens.avatarBackground.map { Color(pair: $0) }
            ) { _ in }
            .accessibilityIdentifier("state-avatar")
        }
    }

    @ViewBuilder
    private var messageText: some View {
        switch message {
        case .localized(let resource):
            MaxTheme.text(resource, style: .rowSubtitle)
        case .verbatim(let string):
            MaxTheme.verbatim(string, style: .rowSubtitle)
        case nil:
            EmptyView()
        }
    }
}

/// The small empty state for a narrow panel segment (the Mac
/// inspector's): a 40 pt icon circle and one line.
public struct MaxCompactStateView: View {
    private let icon: MaxIcon
    private let title: LocalizedStringResource
    @Environment(\.maxStateFill) private var fill

    public init(icon: MaxIcon, title: LocalizedStringResource) {
        self.icon = icon
        self.title = title
    }

    public var body: some View {
        HStack(spacing: 10) {
            icon.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 20, height: 20)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .frame(width: 40, height: 40)
                .background(fill.color, in: Circle())
                .accessibilityHidden(true)
            MaxTheme.text(title, style: .rowSubtitle)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
        }
        .padding(.vertical, 8)
        .accessibilityElement(children: .contain)
    }
}

/// A failure that keeps the rows already on screen: one line under the
/// screen title with a small alert glyph, the owner-facing sentence, and a
/// "Try again" text button.
public struct MaxInlineError: View {
    private let message: String
    private let action: MaxStateAction
    @Environment(\.maxStateFill) private var fill

    public init(message: String, action: MaxStateAction) {
        self.message = message
        self.action = action
    }

    public var body: some View {
        HStack(alignment: .center, spacing: 10) {
            MaxIcon.alert.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 16, height: 16)
                .foregroundStyle(MaxTheme.ColorToken.destructive.color)
                .accessibilityHidden(true)
            MaxTheme.verbatim(message, style: .caption)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityIdentifier("inline-error-message")
            Button(action: action.perform) {
                ZStack {
                    MaxTheme.text(action.title, style: .namePill, color: .textPrimary)
                        .opacity(action.isRunning ? 0 : 1)
                    if action.isRunning {
                        ProgressView().controlSize(.small)
                    }
                }
                .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .disabled(action.isRunning)
            .accessibilityIdentifier("inline-error-action")
        }
        .padding(.horizontal, 14)
        .background(
            fill.color,
            in: RoundedRectangle(cornerRadius: 16, style: .continuous)
        )
        // Contain, not combine: on the Mac a combined row becomes one button
        // labelled with the message, and "Try again" disappears.
        .accessibilityElement(children: .contain)
    }
}

/// The glass capsule every state action uses: 44 pt tall, the label in the
/// name-pill style, a spinner in place of the label while it runs. Muted
/// glass on a page state; accent-tinted glass (and its on-accent label) on
/// a connection screen.
struct MaxStateButton: View {
    let action: MaxStateAction
    var style: MaxStateActionStyle = .muted
    @Environment(\.maxStateFill) private var fill
    @Environment(AppearanceSettingsStore.self) private var appearance: AppearanceSettingsStore?

    var body: some View {
        Button(action: action.perform) {
            ZStack {
                label.opacity(action.isRunning ? 0 : 1)
                if action.isRunning {
                    ProgressView()
                        .controlSize(.small)
                        .tint(style == .filledAccent ? Color(pair: appearance.tokens.onAccent) : nil)
                }
            }
            .padding(.horizontal, 20)
            .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
            .modifier(MaxStateButtonSurface(style: style, fill: fill, accent: accentColor))
            .contentShape(Capsule())
        }
        .buttonStyle(MaxPressedOpacityStyle())
        .disabled(action.isRunning)
        .accessibilityIdentifier("state-action")
    }

    private var label: Text {
        switch style {
        case .muted:
            return MaxTheme.text(action.title, style: .namePill, color: .textPrimary)
        case .filledAccent:
            return MaxTheme.text(action.title, style: .namePill, colorPair: appearance.tokens.onAccent)
        }
    }

    private var accentColor: Color {
        Color(pair: appearance.tokens.accent)
    }
}

/// The glass dress of a state action: plain glass for the muted style, the
/// accent-tinted primary glass for the filled one.
private struct MaxStateButtonSurface: ViewModifier {
    let style: MaxStateActionStyle
    let fill: MaxTheme.ColorToken
    let accent: Color

    @ViewBuilder
    func body(content: Content) -> some View {
        switch style {
        case .muted:
            content.maxGlassSurface(Capsule(), fill: fill)
        case .filledAccent:
            content.maxProminentGlassSurface(Capsule(), tint: accent)
        }
    }
}

/// Dims a custom-drawn button while it is pressed, the way system buttons do.
public struct MaxPressedOpacityStyle: ButtonStyle {
    public init() {}

    public func makeBody(configuration: Configuration) -> some View {
        configuration.label.opacity(configuration.isPressed ? 0.6 : 1)
    }
}

extension EnvironmentValues {
    /// The fill of a state's icon circle, inline error and action capsule:
    /// `surfaceMuted` on a screen's `background`, `groupedSurface` on a grouped
    /// settings page, where `surfaceMuted` would match the page in light mode.
    @Entry public var maxStateFill: MaxTheme.ColorToken = .surfaceMuted
}

/// The measures of the shared states, from `docs/design/states.md`, "States".
public enum MaxStateMetrics {
    public static let iconCircle: CGFloat = 56
    /// The mascot above a connection state: larger than the icon circle it
    /// replaces, smaller than the inspector header's 120 pt avatar.
    public static let avatarSize: CGFloat = 96
    public static let textWidth: CGFloat = 320
    /// The gap between the screen title and a full-area state.
    public static let topInset: CGFloat = 48
}
